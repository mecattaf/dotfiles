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
// Gemma shared-prefix reuse across question branches: off, so every branch
// runs its full sequence as the published release does.
inline constexpr bool kGemmaPrefixReuse = false;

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
