// SPDX-License-Identifier: MIT
// E4M3 helpers adapted from Gufo 06aea4c, ds41_v41.hip.cpp (MIT).
// E2M1 threshold/sign rules follow REAX Engine 2cccfee6, fp4_triton._quant16
// (MIT). This isolated preparation is not part of a registered provider.
#pragma once

#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>

#if defined(__HIPCC__)
#define REAX_NV_HD __host__ __device__ inline
#else
#define REAX_NV_HD inline
#endif

namespace reax::nvfp4_preparation {
REAX_NV_HD float DivideRn(float numerator, float denominator) {
  // Strict HIP/C++ fdiv, with no fast-math, reciprocal approximation or
  // fpmath tolerance metadata. Compile with IEEE denormal preservation.
  // The pinned headers declare __ocml_div_rte_f32 but its device bitcode
  // does not define it; calling that declaration is not a usable primitive.
  return numerator / denominator;
}
REAX_NV_HD float FromBits(std::uint32_t value) {
  return __builtin_bit_cast(float, value);
}
REAX_NV_HD std::uint32_t Bits(float value) {
  return __builtin_bit_cast(std::uint32_t, value);
}
REAX_NV_HD float Bf16(std::uint16_t value) {
  return FromBits(std::uint32_t{value} << 16);
}

// Native Gufo's positive E4M3FN helper, including subnormal spacing and RNE.
REAX_NV_HD float RoundScale(float value) {
  const float a = fminf(fabsf(value), 448.0F);
  float step;
  if (a < 0.015625F) {
    step = 0.001953125F;
  } else {
    int exponent = 0;
    frexpf(a, &exponent);
    step = ldexpf(1.0F, exponent - 1 - 3);
  }
  return fminf(rintf(a / step) * step, 448.0F);
}
REAX_NV_HD std::uint8_t ScaleByte(float rounded) {
  if (rounded < 0.015625F)
    return static_cast<std::uint8_t>(rounded * 512.0F);
  const auto bits = Bits(rounded);
  return static_cast<std::uint8_t>((((bits >> 23) - 120U) << 3) |
                                    ((bits >> 20) & 7U));
}
REAX_NV_HD float ScaleValue(std::uint8_t value) {
  const auto exponent = std::uint32_t{value} >> 3;
  const auto mantissa = std::uint32_t{value} & 7U;
  return exponent ? FromBits(((exponent + 120U) << 23) | (mantissa << 20))
                  : static_cast<float>(mantissa) * 0.001953125F;
}
REAX_NV_HD float CodeValue(std::uint8_t value) {
  const auto magnitude = std::uint32_t{value} & 7U;
  const auto bits = magnitude < 2U
                        ? (magnitude ? 0x3f000000U : 0U)
                        : ((((magnitude >> 1) + 126U) << 23) |
                           ((magnitude & 1U) << 22));
  return FromBits(bits | ((std::uint32_t{value} & 8U) << 28));
}
REAX_NV_HD std::uint8_t Code(float q) {
  const float a = fabsf(q);
  const auto index = static_cast<unsigned>(a > 0.25F) +
                     static_cast<unsigned>(a >= 0.75F) +
                     static_cast<unsigned>(a > 1.25F) +
                     static_cast<unsigned>(a >= 1.75F) +
                     static_cast<unsigned>(a > 2.5F) +
                     static_cast<unsigned>(a >= 3.5F) +
                     static_cast<unsigned>(a > 5.0F);
  // Sign is taken before magnitude rounding but after division/clamping.
  // A negative input zero produces positive code zero, matching Triton.
  return static_cast<std::uint8_t>(index | ((q < 0) ? 8U : 0U));
}

struct Block {
  std::uint8_t packed[8];
  std::uint8_t scale;
  float dequantized[16];
};

// Inputs already hold BF16 bits. g is the F32 reciprocal of the checkpoint's
// input_global_scale. Compile with strict floating arithmetic and no fusion.
// Output dequantization deliberately keeps (E2M1 * local_scale) * g order.
REAX_NV_HD Block QuantizeBlock(const std::uint16_t* input, float g) {
  float values[16];
  float maximum = 0;
  for (unsigned i = 0; i < 16; ++i) {
    values[i] = Bf16(input[i]);
    maximum = fmaxf(maximum, fabsf(values[i]));
  }
  const float scaled = fminf(DivideRn(maximum, 6.0F * g), 448.0F);
  const float local = RoundScale(scaled);
  const float denominator = fmaxf(local * g, 1e-30F);
  Block out{};
  out.scale = ScaleByte(local);
  for (unsigned i = 0; i < 16; ++i) {
    const float q = fminf(fmaxf(DivideRn(values[i], denominator), -6.0F), 6.0F);
    const auto code = Code(q);
    out.packed[i / 2] |= static_cast<std::uint8_t>(code << (4 * (i % 2)));
    const float unscaled = CodeValue(code) * local;
    out.dequantized[i] = unscaled * g;
  }
  return out;
}

// Same 128x4 blocked scale address as REAX/Torch SWIZZLE_32_4_4.
REAX_NV_HD std::size_t ScaleOffset(std::size_t row, std::size_t group,
                                    std::size_t columns) {
  const auto column_blocks = ((columns / 16) + 3) / 4;
  return ((row / 128) * column_blocks + group / 4) * 512 +
         (row % 32) * 16 + ((row % 128) / 32) * 4 + group % 4;
}
}  // namespace reax::nvfp4_preparation

#undef REAX_NV_HD
