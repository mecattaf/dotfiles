// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <cstdint>
#include <span>
#include <vector>

namespace reax::gemma {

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

// Official readout: final-normalized hidden rounded to backbone BF16, promoted
// to F32 @ dedicated readout F32.T,
// softcap30, /question-type temperature, option-only softmax. This head is
// native C++ and deliberately keeps F32 even when the backbone is quantized.
[[nodiscard]] std::vector<float> Readout(
    std::span<const float> hidden, std::span<const float> weight,
    std::uint32_t options, float cap = 30.0F, float temperature = 1.0F);

}  // namespace reax::gemma
