// SPDX-License-Identifier: Apache-2.0
#include "decision_contract.hpp"
#include <algorithm>
#include <bit>
#include <cmath>
#include <stdexcept>
#include <set>
#include <string>

namespace reax::gemma {

void ValidateArtifactPrecision(const gufo::core::GgufReader& reader,
                                  ArtifactPrecision precision) {
  using gufo::core::GgmlType;
  if (precision == ArtifactPrecision::kReference16) {
    for (const auto& tensor : reader.GetTensors())
      if (tensor.type != GgmlType::kF32 && tensor.type != GgmlType::kBF16)
        throw std::runtime_error("Gemma reference artifact contains an unqualified weight precision");
    return;
  }
  if (precision != ArtifactPrecision::kQ8Candidate)
    throw std::invalid_argument("unknown Gemma artifact precision policy");
  std::set<std::string> projections;
  for (std::size_t layer = 0; layer < 60; ++layer) {
    const auto at = "blk." + std::to_string(layer) + ".";
    for (const auto* suffix : {"attn_q.weight", "attn_k.weight", "attn_output.weight",
                              "ffn_gate.weight", "ffn_up.weight", "ffn_down.weight"})
      projections.insert(at + suffix);
    if (layer % 6 != 5) projections.insert(at + "attn_v.weight");
  }
  for (const auto& name : projections) {
    const auto* tensor = reader.FindTensor(name);
    if (!tensor || tensor->type != GgmlType::kQ8_0)
      throw std::runtime_error("Gemma Q8 candidate requires a Q8_0 projection: " + name);
  }
  const auto* embedding = reader.FindTensor("token_embd.weight");
  if (!embedding || embedding->type != GgmlType::kBF16)
    throw std::runtime_error("Gemma Q8 candidate must preserve its BF16 embedding");
  for (const auto& tensor : reader.GetTensors())
    if (!projections.contains(std::string(tensor.name)) &&
        tensor.name != "token_embd.weight" && tensor.type != GgmlType::kF32)
      throw std::runtime_error("Gemma Q8 candidate must preserve F32 control/readout: " +
                                 std::string(tensor.name));
}

std::vector<VirtualBranch> Expand(const Layout& s) {
  const auto n = s.tokens.size();
  if (n == 0 || s.positions.size() != n || s.segments.size() != n ||
      s.markers.empty()) {
    throw std::invalid_argument("karpo layout has missing rows/markers");
  }
  std::size_t shared = 0;
  while (shared < n && s.segments[shared] == 0) {
    if (s.positions[shared] != shared) {
      throw std::invalid_argument("karpo shared positions must start at zero");
    }
    ++shared;
  }
  if (shared == 0) {
    throw std::invalid_argument("karpo layout needs a nonempty shared block");
  }
  std::vector<VirtualBranch> result;
  const auto append = [&](std::size_t first, std::size_t end,
                          std::uint32_t shared_rows) {
    VirtualBranch out{};
    out.shared_rows = shared_rows;
    for (std::size_t row = 0; row < shared; ++row) {
      out.source_rows.push_back(row);
      out.tokens.push_back(s.tokens[row]);
    }
    for (auto row = first; row < end; ++row) {
      if (s.positions[row] != shared + row - first) {
        throw std::invalid_argument("karpo branch positions must restart after shared rows");
      }
      out.source_rows.push_back(row);
      out.tokens.push_back(s.tokens[row]);
    }
    if (out.tokens.size() > 32768) {
      throw std::invalid_argument("karpo virtual sequence exceeds32768; never truncate");
    }
    out.marker = static_cast<std::uint32_t>(out.tokens.size() - 1);
    out.global_key_ends.assign(out.tokens.size(), static_cast<std::uint32_t>(out.tokens.size()));
    if (shared_rows != 0) {
      std::fill_n(out.global_key_ends.begin(), shared_rows, shared_rows);
    }
    result.push_back(std::move(out));
  };
  if (shared == n) {
    if (s.markers.size() != 1 || s.markers[0] != n - 1) {
      throw std::invalid_argument("single-question marker must be its last row");
    }
    append(n, n, 0);
    return result;
  }
  std::size_t first = shared;
  std::uint32_t expected_segment = 1;
  while (first < n) {
    if (s.segments[first] != expected_segment) {
      throw std::invalid_argument("karpo branches must be contiguous numbered segments");
    }
    auto end = first + 1;
    while (end < n && s.segments[end] == expected_segment) ++end;
    if (result.size() >= s.markers.size() || s.markers[result.size()] != end - 1) {
      throw std::invalid_argument("karpo marker must be each branch's last row");
    }
    append(first, end, static_cast<std::uint32_t>(shared));
    first = end;
    ++expected_segment;
  }
  if (result.size() != s.markers.size()) {
    throw std::invalid_argument("karpo has extra markers");
  }
  return result;
}

SharedPrefixPass SharedPrefix(const Layout& s) {
  // Expand holds the whole contract (positions, contiguous numbered
  // segments, one marker per branch at its last row, the 32768-row virtual
  // bound); its branches give the segment boundaries.
  const auto branches = Expand(s);
  SharedPrefixPass pass;
  if (branches.front().shared_rows == 0) {
    throw std::invalid_argument("shared-prefix reuse needs a multi-question layout");
  }
  pass.shared_rows = branches.front().shared_rows;
  std::uint32_t first = pass.shared_rows;
  for (const auto& branch : branches) {
    const auto rows = static_cast<std::uint32_t>(branch.tokens.size()) - pass.shared_rows;
    if (branch.shared_rows != pass.shared_rows || rows == 0 ||
        branch.source_rows[pass.shared_rows] != first) {
      throw std::logic_error("shared-prefix segments disagree with Expand");
    }
    pass.branch_first.push_back(first);
    pass.branch_rows.push_back(rows);
    first += rows;
  }
  if (first != s.tokens.size()) {
    throw std::logic_error("shared-prefix segments do not cover the layout");
  }
  pass.markers = s.markers;
  return pass;
}

std::uint32_t SharedPrefixPass::rows() const {
  std::uint32_t total = shared_rows;
  for (const auto b : branch_rows) total += b;
  return total;
}

std::uint32_t SharedPrefixPass::longest_branch() const {
  return shared_rows + *std::max_element(branch_rows.begin(), branch_rows.end());
}

std::uint32_t SharedPrefixPass::shortest_branch() const {
  return shared_rows + *std::min_element(branch_rows.begin(), branch_rows.end());
}

std::vector<float> Readout(std::span<const float> hidden,
                           std::span<const float> weight,
                           std::uint32_t options, float cap, float temperature) {
  if (hidden.empty() || options == 0 || options > 255 ||
      weight.size() != 255 * hidden.size() || !std::isfinite(cap) || cap <= 0 ||
      !std::isfinite(temperature) || temperature <= 0) {
    throw std::invalid_argument("invalid karpo dedicated F32 readout shape/settings");
  }
  std::vector<float> logits(options);
  std::vector<float> bf16(hidden.size());
  for (std::size_t d = 0; d < hidden.size(); ++d) {
    if (!std::isfinite(hidden[d])) throw std::invalid_argument("nonfinite final hidden state");
    const auto bits = std::bit_cast<std::uint32_t>(hidden[d]);
    const auto rounded = (bits + 0x7FFFU + ((bits >> 16U) & 1U)) & 0xFFFF0000U;
    bf16[d] = std::bit_cast<float>(rounded);
  }
  for (std::uint32_t row = 0; row < options; ++row) {
    float sum = 0;
    for (std::size_t d = 0; d < hidden.size(); ++d) {
      sum += bf16[d] * weight[row * hidden.size() + d];
    }
    logits[row] = cap * std::tanh(sum / cap) / temperature;
    if (!std::isfinite(logits[row])) {
      throw std::invalid_argument("nonfinite karpo readout");
    }
  }
  const float maximum = *std::max_element(logits.begin(), logits.end());
  float sum = 0;
  for (float& value : logits) { value = std::exp(value - maximum); sum += value; }
  for (float& value : logits) value /= sum;
  return logits;
}

std::vector<float> RawReadout(std::span<const float> hidden,
                              std::span<const float> weight) {
  if (hidden.empty() || weight.size() != 255 * hidden.size())
    throw std::invalid_argument("invalid karpo dedicated F32 readout shape");
  std::vector<float> bf16(hidden.size());
  for (std::size_t d = 0; d < hidden.size(); ++d) {
    if (!std::isfinite(hidden[d])) throw std::invalid_argument("nonfinite final hidden state");
    const auto bits = std::bit_cast<std::uint32_t>(hidden[d]);
    const auto rounded = (bits + 0x7FFFU + ((bits >> 16U) & 1U)) & 0xFFFF0000U;
    bf16[d] = std::bit_cast<float>(rounded);
  }
  std::vector<float> logits(255);
  for (std::uint32_t row = 0; row < 255; ++row) {
    float sum = 0;
    for (std::size_t d = 0; d < hidden.size(); ++d) {
      sum += bf16[d] * weight[row * hidden.size() + d];
    }
    logits[row] = sum;
  }
  return logits;
}

}  // namespace reax::gemma
