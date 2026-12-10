// SPDX-License-Identifier: MIT
#pragma once

#include <hip/hip_runtime.h>

#include <cstddef>
#include <cstdint>

namespace reax::nvfp4_preparation {
std::size_t SwizzledScaleBytes(std::size_t rows, std::size_t columns);
// Device buffers supplied explicitly by a later numerical probe. No allocator,
// registration, model loader or existing inference path calls this primitive.
// Finite BF16 input, K divisible by16; raw calibration must have a finite,
// positive F32 reciprocal with finite 6*g. Output buffers are nonoverlapping.
// packed [M,K/2], logical_scales [M,K/16], swizzled_scales [padded_tiles*512],
// dequantized [M,K] F32. All outputs are required.
void LaunchActivationRound(
    const std::uint16_t* input, std::size_t rows, std::size_t columns,
    float input_global_scale, std::uint8_t* packed,
    std::uint8_t* logical_scales, std::uint8_t* swizzled_scales,
    float* dequantized, hipStream_t stream);
}  // namespace reax::nvfp4_preparation
