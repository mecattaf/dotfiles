// SPDX-License-Identifier: MIT
#pragma once
#include <cstddef>
#include <cstdint>
namespace reax::common {
// GGUF Q8_0: blocks of 32 = {binary16 d; int8 q[32]}, 34 bytes. Must equal ggml
// quantize_row_q8_0_ref: amax over the block; d = amax / 127 in FP32; id = d ? 1/d : 0;
// q = roundf(x * id); d stored through the FP32-to-FP16 round-to-nearest-even conversion.
// count is a multiple of 32; out holds count / 32 * 34 bytes.
void QuantizeQ8Rows(const float* x, std::size_t count, std::uint8_t* out);
// Little-endian BF16 input, widened exactly to FP32 first.
void QuantizeQ8RowsFromBf16(const std::uint16_t* x, std::size_t count, std::uint8_t* out);
}  // namespace reax::common
