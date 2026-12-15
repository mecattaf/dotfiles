// SPDX-License-Identifier: MIT
#include "activation.hpp"
#include "quantize.hpp"

#include <cmath>
#include <limits>
#include <stdexcept>
#include <string>

namespace reax::nvfp4_preparation {
namespace {
void Check(hipError_t error) {
  if (error != hipSuccess) throw std::runtime_error(hipGetErrorString(error));
}
__global__ void ActivationRound(const std::uint16_t* input, std::size_t groups,
                                  std::size_t columns, float g,
                                  std::uint8_t* packed,
                                  std::uint8_t* logical_scales,
                                  std::uint8_t* swizzled_scales,
                                  float* dequantized) {
  const std::size_t index = std::size_t{blockIdx.x} * blockDim.x + threadIdx.x;
  if (index >= groups) return;
  const auto result = QuantizeBlock(input + index * 16, g);
  const auto groups_per_row = columns / 16;
  const auto row = index / groups_per_row;
  const auto group = index % groups_per_row;
  logical_scales[index] = result.scale;
  swizzled_scales[ScaleOffset(row, group, columns)] = result.scale;
  for (unsigned i = 0; i < 8; ++i) packed[index * 8 + i] = result.packed[i];
  for (unsigned i = 0; i < 16; ++i)
    dequantized[index * 16 + i] = result.dequantized[i];
}
}  // namespace

std::size_t SwizzledScaleBytes(std::size_t rows, std::size_t columns) {
  if (rows == 0 || columns == 0 || columns % 16 != 0 ||
      rows > std::numeric_limits<std::size_t>::max() - 127 ||
      columns / 16 > std::numeric_limits<std::size_t>::max() - 3)
    throw std::invalid_argument("invalid NVFP4 matrix geometry");
  const auto row_blocks = (rows + 127) / 128;
  const auto column_blocks = (columns / 16 + 3) / 4;
  if (row_blocks > std::numeric_limits<std::size_t>::max() / 512 / column_blocks)
    throw std::invalid_argument("NVFP4 scale geometry overflows");
  return row_blocks * column_blocks * 512;
}
void LaunchActivationRound(
    const std::uint16_t* input, std::size_t rows, std::size_t columns,
    float input_global_scale, std::uint8_t* packed,
    std::uint8_t* logical_scales, std::uint8_t* swizzled_scales,
    float* dequantized, hipStream_t stream) {
  const auto scale_bytes = SwizzledScaleBytes(rows, columns);
  if (!input || !packed || !logical_scales || !swizzled_scales || !dequantized ||
      !std::isfinite(input_global_scale) || input_global_scale <= 0 ||
      rows > std::numeric_limits<std::size_t>::max() / columns)
    throw std::invalid_argument("invalid NVFP4 device buffers or calibration");
  const float g = 1.0F / input_global_scale;
  if (!std::isfinite(g) || g <= 0 || !std::isfinite(6.0F * g))
    throw std::invalid_argument("NVFP4 global reciprocal is outside the finite reference contract");
  const auto groups = rows * (columns / 16);
  const auto blocks = groups / 128 + (groups % 128 != 0);
  if (blocks > std::numeric_limits<unsigned>::max())
    throw std::invalid_argument("NVFP4 grid geometry overflows");
  Check(hipMemsetAsync(swizzled_scales, 0, scale_bytes, stream));
  ActivationRound<<<static_cast<unsigned>(blocks), 128, 0, stream>>>(
      input, groups, columns, g, packed, logical_scales, swizzled_scales, dequantized);
  Check(hipGetLastError());
}
}  // namespace reax::nvfp4_preparation
