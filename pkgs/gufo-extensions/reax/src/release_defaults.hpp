// SPDX-License-Identifier: MIT
#pragma once

#include <string_view>

namespace reax {
// The shipped configuration of the release route. Each default is chosen by a
// measured rule in the qualification evidence (docs/QUALITY.md); change one
// only together with that evidence.

// Karpo's activations in the packed NVFP4 GEMM: 16-bit (W4A16) or the
// release's own 4-bit activation quantizer (W4A4).
enum class KarpoActivations { kA16, kA4 };
inline constexpr KarpoActivations kKarpoActivations = KarpoActivations::kA16;
// Gemma shared-prefix reuse across question branches: on. One segmented pass
// serves every question of a request instead of one full pass per question
// (4-12x faster on multi-question requests). Not bitwise with the per-question
// path, but within T3 on 85 Utopia and 33 Karpo multi-question rows with no
// flips (evidence/gpu/r4-prefix-reuse.json, r4-default-addendum.json).
inline constexpr bool kGemmaPrefixReuse = true;

[[nodiscard]] constexpr std::string_view KarpoActivationsName(KarpoActivations value) {
  return value == KarpoActivations::kA16 ? "a16" : "a4";
}

// What the release route reports (provenance.precision, .arithmetic,
// .qualified). qualified becomes true only with the evidence that the
// ensemble meets its published-output acceptance.
inline constexpr std::string_view kReleasePrecision =
    kKarpoActivations == KarpoActivations::kA16 ? "resident-ud-q8_0-karpo-nvfp4-w4a16"
                                                : "resident-ud-q8_0-karpo-nvfp4-w4a4";
inline constexpr std::string_view kReleaseArithmetic =
    kKarpoActivations == KarpoActivations::kA16
        ? "Utopia and D3 Q8_0 quantized at load from the official BF16 weights (BF16 "
          "embeddings; D3 GDN alpha/beta/output BF16; FP32 norms); Karpo official NVFP4 "
          "weights in a packed F16-WMMA GEMM with 16-bit activations; FP32 readouts"
        : "Utopia and D3 Q8_0 quantized at load from the official BF16 weights (BF16 "
          "embeddings; D3 GDN alpha/beta/output BF16; FP32 norms); Karpo official NVFP4 "
          "weights in a packed F16-WMMA GEMM with NVFP4 activations; FP32 readouts";
inline constexpr bool kReleaseQualified = false;
}  // namespace reax
