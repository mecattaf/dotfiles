// SPDX-License-Identifier: MIT
// GGUF Q8_0 quantization, byte-identical to ggml's quantize_row_q8_0_ref, the
// routine llama-quantize runs for Q8_0 (quantize_q8_0 ignores the importance
// matrix and calls the reference row quantizer). The half conversion of the
// block scale follows ggml_compute_fp32_to_fp16 (ggml-impl.h), the portable
// round-to-nearest-even conversion that F16C hardware also implements.
#include "common/q8_quantize.hpp"

#include <bit>
#include <cmath>
#include <cstring>

#if defined(__FAST_MATH__)
#error "q8_quantize.cpp needs IEEE arithmetic: Q8_0 bytes must equal ggml's"
#endif

namespace reax::common {
namespace {

static_assert(std::endian::native == std::endian::little,
              "GGUF and safetensors payloads are little-endian");

constexpr std::size_t kBlock = 32;
constexpr std::size_t kBlockBytes = 34;

std::uint32_t Bits(float value) noexcept {
  return std::bit_cast<std::uint32_t>(value);
}
float FromBits(std::uint32_t bits) noexcept {
  return std::bit_cast<float>(bits);
}

// ggml_compute_fp32_to_fp16: round to nearest even, NaN to 0x7E00.
std::uint16_t Fp32ToFp16(float f) noexcept {
  const float scale_to_inf = FromBits(UINT32_C(0x77800000));
  const float scale_to_zero = FromBits(UINT32_C(0x08800000));
  float base = (std::fabs(f) * scale_to_inf) * scale_to_zero;
  const std::uint32_t w = Bits(f);
  const std::uint32_t shl1_w = w + w;
  const std::uint32_t sign = w & UINT32_C(0x80000000);
  std::uint32_t bias = shl1_w & UINT32_C(0xFF000000);
  if (bias < UINT32_C(0x71000000)) {
    bias = UINT32_C(0x71000000);
  }
  base = FromBits((bias >> 1) + UINT32_C(0x07800000)) + base;
  const std::uint32_t bits = Bits(base);
  const std::uint32_t exp_bits = (bits >> 13) & UINT32_C(0x00007C00);
  const std::uint32_t mantissa_bits = bits & UINT32_C(0x00000FFF);
  const std::uint32_t nonsign = exp_bits + mantissa_bits;
  return static_cast<std::uint16_t>(
      (sign >> 16) | (shl1_w > UINT32_C(0xFF000000) ? UINT32_C(0x7E00) : nonsign));
}

// roundf (half away from zero) for |v| < 2^31. v - trunc(v) is exact for
// every float, so the comparison with one half decides like roundf does.
inline int RoundHalfAway(float v) noexcept {
  const int t = static_cast<int>(v);
  const float fraction = v - static_cast<float>(t);
  return t + static_cast<int>(fraction >= 0.5F) - static_cast<int>(fraction <= -0.5F);
}

inline void QuantizeBlock(const float* x, std::uint8_t* out) noexcept {
  float amax = 0.0F;
  for (std::size_t j = 0; j < kBlock; ++j) {
    const float v = std::fabs(x[j]);
    amax = amax > v ? amax : v;  // ggml MAX(amax, fabsf(v))
  }
  const float d = amax / 127.0F;  // ((1 << 7) - 1)
  const float id = d != 0.0F ? 1.0F / d : 0.0F;
  const std::uint16_t half = Fp32ToFp16(d);
  std::memcpy(out, &half, sizeof(half));
  for (std::size_t j = 0; j < kBlock; ++j) {
    const float x0 = x[j] * id;
    out[2 + j] = static_cast<std::uint8_t>(static_cast<std::int8_t>(RoundHalfAway(x0)));
  }
}

}  // namespace

void QuantizeQ8Rows(const float* x, std::size_t count, std::uint8_t* out) {
  for (std::size_t block = 0; block < count / kBlock; ++block) {
    QuantizeBlock(x + block * kBlock, out + block * kBlockBytes);
  }
}

void QuantizeQ8RowsFromBf16(const std::uint16_t* x, std::size_t count, std::uint8_t* out) {
  float widened[kBlock];
  for (std::size_t block = 0; block < count / kBlock; ++block) {
    const std::uint16_t* source = x + block * kBlock;
    for (std::size_t j = 0; j < kBlock; ++j) {
      widened[j] = FromBits(static_cast<std::uint32_t>(source[j]) << 16U);
    }
    QuantizeBlock(widened, out + block * kBlockBytes);
  }
}

}  // namespace reax::common
