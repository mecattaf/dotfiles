// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <cstdint>
#include <span>
#include <vector>
#include <gufo/ext/gguf_reader.hpp>

namespace reax::gemma {

enum class ArtifactPrecision { kReference16, kQ8Candidate };
// CPU format policy. The candidate's 410 dense projections are Q8_0; its
// embedding remains BF16 and every control vector/scalar and readout is F32.
// Identity, complete geometry and sidecar checks still belong to the caller.
void ValidateArtifactPrecision(const gufo::core::GgufReader& reader,
    ArtifactPrecision precision = ArtifactPrecision::kReference16);

// Matches engine/karpo_contract.py Sequence_ after its tokenizer/layout.
struct Layout {
  std::vector<std::int32_t> tokens;
  std::vector<std::uint32_t> positions;
  std::vector<std::uint32_t> segments;
  std::vector<std::uint32_t> markers;
};

// One full, unchunked donor forward. Repeated shared rows are independent
// copies; global key_ends prevents them from ever reading branch rows.
struct VirtualBranch {
  std::vector<std::int32_t> tokens;
  std::vector<std::uint32_t> source_rows;
  std::vector<std::uint32_t> global_key_ends;
  std::uint32_t shared_rows;  // 0 for a single question's all-segment-0 layout
  std::uint32_t marker;
};

[[nodiscard]] std::vector<VirtualBranch> Expand(const Layout& source);

// Shared-prefix reuse: the unexpanded layout as one forward of
// [shared | branch 1 | ... | branch n] rows. Branch i's rows keep their
// layout positions (shared_rows + j), so row for row they compute what
// Expand's virtual branch i computes: the shared rows once, each branch's
// rows against the shared rows and its own rows only. Requires a
// multi-question layout and applies Expand's validation.
struct SharedPrefixPass {
  std::uint32_t shared_rows = 0;               // S
  std::vector<std::uint32_t> branch_first;     // layout row of each branch's first row
  std::vector<std::uint32_t> branch_rows;      // b_i
  std::vector<std::uint32_t> markers;          // layout marker rows, source order
  // Rows of the single forward: S + sum(b_i), the layout's own length.
  [[nodiscard]] std::uint32_t rows() const;
  // Longest virtual branch S + max(b_i): the rows Expand's passes need.
  [[nodiscard]] std::uint32_t longest_branch() const;
  // Shortest virtual branch S + min(b_i).
  [[nodiscard]] std::uint32_t shortest_branch() const;
};
[[nodiscard]] SharedPrefixPass SharedPrefix(const Layout& source);

// Official readout: final-normalized hidden rounded to backbone BF16, promoted
// to F32 @ dedicated readout F32.T,
// softcap30, /question-type temperature, option-only softmax. This head is
// native C++ and deliberately keeps F32 even when the backbone is quantized.
[[nodiscard]] std::vector<float> Readout(
    std::span<const float> hidden, std::span<const float> weight,
    std::uint32_t options, float cap = 30.0F, float temperature = 1.0F);
// Diagnostic: all 255 dedicated-head logits before softcap and temperature,
// with Readout's BF16 hidden rounding and per-row summation order.
[[nodiscard]] std::vector<float> RawReadout(
    std::span<const float> hidden, std::span<const float> weight);

}  // namespace reax::gemma
