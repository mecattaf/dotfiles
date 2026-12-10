// SPDX-License-Identifier: MIT
// REAX: dense binary16-WMMA GEMMs over compressed-tensors NVFP4 weights.
//
// The kernel is half_gemm.hip.cpp's DenseF16GEMMKernel (the Gufo fork's
// feat/gemma 83b764b4, as vendored here) with its Q8_0 weight stage replaced
// by an NVFP4 stage. The NVFP4 decode is a compressed-tensors-order port of
// Gufo 0.41.0 (06aea4c2a05a199eb053e10a14ec6ee4b858673f)
// src/models/inkling2/hip/fast.hip: nib4_to_half (byte-permute lookup of the
// E2M1 magnitudes as binary16 high bytes, sign from nibble bit 3), dq_nv16
// (the binary16 product with the block scale) and ue4m3 (scale decode without
// FP32 denormals). See ../VENDORED.md.
//
// Build with half_gemm.hip.cpp's flags (-O3 -ffast-math -fno-finite-math-only)
// so the GeGLU epilogue rounds as Gemma's separate GeGLU pass.
#include "hip/nvfp4_gemm.hpp"

#include <hip/hip_fp16.h>

#include <cmath>
#include <cstdint>

namespace reax::gemma::native_donor::rocm {

namespace {

constexpr unsigned kThreads = 256;

using v16h = __attribute__((__vector_size__(16 * sizeof(_Float16)))) _Float16;
using v8f = __attribute__((__vector_size__(8 * sizeof(float)))) float;

__device__ __forceinline__ v8f Wmma(v16h a, v16h b, v8f c) {
  return __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(a, b, c);
}

// E2M1 magnitudes (codes 0-7: 0, 0.5, 1, 1.5, 2, 3, 4, 6) as binary16 high
// bytes; every one has a zero low byte. Inkling's nib4_to_half table holds
// twice these values and folds the half into its scale; here the scale is
// the E4M3FN value itself, and both products are exact.
constexpr std::uint32_t kE2m1Lo = 0x3E3C3800U;  // codes 0-3
constexpr std::uint32_t kE2m1Hi = 0x46444240U;  // codes 4-7

/// One packed word (bytes b0..b3; byte i holds element 2i in its low nibble
/// and 2i + 1 in its high nibble) to eight binary16 E2M1 values in element
/// order, two per output word.
__device__ __forceinline__ void E2m1Word(std::uint32_t w, std::uint32_t out[4]) {
  const std::uint32_t lo = w & 0x0F0F0F0FU;          // elements 0, 2, 4, 6
  const std::uint32_t hi = (w >> 4) & 0x0F0F0F0FU;   // elements 1, 3, 5, 7
  // High bytes by lookup (selector 0-3: kE2m1Lo, 4-7: kE2m1Hi), sign bit 3
  // of each nibble moved to bit 7.
  const std::uint32_t tl =
      __builtin_amdgcn_perm(kE2m1Hi, kE2m1Lo, lo & 0x07070707U) |
      ((lo << 4) & 0x80808080U);
  const std::uint32_t th =
      __builtin_amdgcn_perm(kE2m1Hi, kE2m1Lo, hi & 0x07070707U) |
      ((hi << 4) & 0x80808080U);
  // Halves (2i, 2i + 1) = (tl byte i, th byte i) as high bytes; selector
  // 0x0C is a zero byte, 0-3 pick tl, 4-7 pick th.
  out[0] = __builtin_amdgcn_perm(th, tl, 0x040C000CU);
  out[1] = __builtin_amdgcn_perm(th, tl, 0x050C010CU);
  out[2] = __builtin_amdgcn_perm(th, tl, 0x060C020CU);
  out[3] = __builtin_amdgcn_perm(th, tl, 0x070C030CU);
}

/// E4M3FN byte to its exact value (Inkling's ue4m3 with bias 7 and the sign
/// bit honoured). NaN encodings are rejected at load (CountNvfp4NanScales).
__device__ __forceinline__ float E4m3fn(std::uint32_t x) {
  const std::uint32_t e = (x >> 3) & 15U;
  const std::uint32_t m = x & 7U;
  const float normal = __uint_as_float(((e + 120U) << 23) | (m << 20));
  const float sub = static_cast<float>(m) * (1.0F / 512.0F);
  const float r = e != 0 ? normal : sub;
  return (x & 0x80U) != 0 ? -r : r;
}

/// 16 packed bytes (32 elements, two 16-element scale blocks) to 32 binary16
/// weights E2M1 x E4M3FN: four 16-byte chunks of eight values each.
__device__ __forceinline__ void DecodeNvfp4Block(uint4 codes,
                                                 std::uint32_t scale_pair,
                                                 uint4 chunk[4]) {
  const __half2 s0 = __half2half2(__float2half(E4m3fn(scale_pair & 0xFFU)));
  const __half2 s1 =
      __half2half2(__float2half(E4m3fn((scale_pair >> 8) & 0xFFU)));
  const std::uint32_t words[4] = {codes.x, codes.y, codes.z, codes.w};
#pragma unroll
  for (int i = 0; i < 4; ++i) {
    std::uint32_t h[4];
    E2m1Word(words[i], h);
    const __half2 s = i < 2 ? s0 : s1;
#pragma unroll
    for (int j = 0; j < 4; ++j) {
      h[j] = __builtin_bit_cast(
          std::uint32_t, __hmul2(__builtin_bit_cast(__half2, h[j]), s));
    }
    chunk[i] = make_uint4(h[0], h[1], h[2], h[3]);
  }
}

/// Gemma 4's gelu_tanh(x) * u, as half_gemm.hip.cpp's GemmaGeGluValue (the
/// expression and build flags of its GeGluValue, out of line like it).
__device__ __attribute__((noinline)) float Nvfp4GeGluValue(float x, float u) {
  constexpr float kSqrt2OverPi = 0.79788456080286535587989211986876F;
  constexpr float kCoefA = 0.044715F;
  const float g =
      0.5F * x * (1.0F + tanhf(kSqrt2OverPi * x * (1.0F + kCoefA * x * x)));
  return g * u;
}

/// Gemma 4's HalfOf: the binary16 store its GeGLU pass writes.
__device__ __forceinline__ __half Nvfp4HalfOf(float v) {
  asm volatile("" : "+v"(v));
  return __float2half(v);
}

/// DenseF16GEMMKernel with an NVFP4 weight stage: block = BM rows x BN
/// tokens, BK 32-element K blocks per LDS stage, waves = WM row groups x WN
/// token groups (8 or 16 waves: 256 or 512 threads). Each (row, K block) unit loads 16 packed bytes and its two
/// scale bytes and is decoded to binary16 once as it is committed to LDS.
/// kTwoChains: per K block, products of elements 0-15 accumulate in one F32
/// chain and 16-31 in another (UnquantizedF16Gemm's order), added at the
/// end; otherwise one chain (DenseF16Gemm's Q8_0 order). kGeGlu: W is the
/// fused [gate | up]; the first half of a wave's row tiles (one or two) take
/// gate rows and the second half the matching up rows, and the epilogue
/// writes binary16 GeGLU rows of width m / 2 into `out_half`. row_scale multiplies every output
/// row's FP32 sum before it is stored (or enters GeGLU).
template<int BM, int BN, int BK, int WM, int WN, int kRowGroup,
         bool kTwoChains, bool kGeGlu = false>
__launch_bounds__(32 * WM * WN) __global__
    void Nvfp4F16GEMMKernel(const std::uint8_t* __restrict__ packed,
                            const std::uint8_t* __restrict__ scales,
                            const float* __restrict__ row_scale,
                            const __half* __restrict__ x, float* __restrict__ y,
                            std::size_t batch, std::size_t m, std::size_t k,
                            __half* __restrict__ out_half = nullptr) {
  constexpr int kT = 32 * WM * WN;
  static_assert(kT == 256 || kT == 512, "8 or 16 waves");
  static_assert(BM % (16 * WM) == 0 && BN % (16 * WN) == 0);
  constexpr int kRowTiles = BM / 16;
  constexpr int kTokTiles = BN / 16;
  constexpr int kWaveRowTiles = kRowTiles / WM;
  constexpr int kWaveTokTiles = kTokTiles / WN;
  constexpr int kAUnits = BM * BK;
  constexpr int kBUnits = BN * BK;
  constexpr int kAPer = (kAUnits + kT - 1) / kT;
  constexpr int kBPer = (kBUnits + kT - 1) / kT;

  constexpr int kLdsChunks = BK * (BM + BN) * 4;
  constexpr int kTransposeChunks =
      WM * WN * 16 * 36 * sizeof(float) / sizeof(uint4);
  constexpr int kLdsStorage =
      kLdsChunks < kTransposeChunks ? kTransposeChunks : kLdsChunks;
  __shared__ __attribute__((aligned(16))) uint4 s_lds[kLdsStorage];
  auto* s_a = reinterpret_cast<uint4(*)[BM][4]>(s_lds);
  auto* s_b = reinterpret_cast<uint4(*)[BN][4]>(s_lds + BK * BM * 4);
  const auto swizzle = [](int row, int c) { return c ^ ((row >> 1) & 3); };

  const int num_kb = static_cast<int>(k / 32);
  const int m_i = static_cast<int>(m);
  const std::size_t packed_row = k / 2;
  const std::size_t scale_row = k / 16;

  const int tid = static_cast<int>(threadIdx.x);
  const int wave_id = tid >> 5;
  const int lane_id = tid & 31;
  const int sub_lane = lane_id & 15;
  const int half_id = lane_id >> 4;
  const int wave_row = wave_id / WN;
  const int wave_tok = wave_id % WN;
  const unsigned row_group = blockIdx.y / kRowGroup;
  const unsigned within = (blockIdx.y % kRowGroup) * gridDim.x + blockIdx.x;
  const int r_block = (row_group * kRowGroup + within % kRowGroup) * BM;
  const int t_block = (within / kRowGroup) * BN;
  const auto token_of = [&](int local) { return t_block + local; };

  // Thread tid stages row (p*kT+tid)/BK and K block (p*kT+tid)%BK; rows
  // past m read the last row with zero scales. GeGLU: local row l of wave
  // tile l / kWaveRows is gate row `out` in its first half, up row
  // m / 2 + `out` in its second.
  constexpr int kWaveRows = BM / WM;
  constexpr int kHalfWave = kWaveRows / 2;
  const std::uint8_t* a_codes_ptr[kAPer];
  const std::uint8_t* a_scale_ptr[kAPer];
  bool a_live[kAPer];
#pragma unroll
  for (int p = 0; p < kAPer; ++p) {
    const int idx = (p * kT) + tid;
    const int r = r_block + idx / BK;
    a_live[p] = idx < kAUnits && r < m_i;
    int weight_row = r;
    if constexpr (kGeGlu) {
      const int l = r - r_block;
      const int out = r_block / 2 + (l / kWaveRows) * kHalfWave + l % kHalfWave;
      weight_row = l % kWaveRows < kHalfWave ? out : out + m_i / 2;
      a_live[p] = idx < kAUnits && out < m_i / 2;
    }
    const auto row =
        static_cast<std::size_t>(a_live[p] ? weight_row : (m_i - 1));
    a_codes_ptr[p] = packed + row * packed_row;
    a_scale_ptr[p] = scales + row * scale_row;
  }
  const __half* b_ptr[kBPer];
#pragma unroll
  for (int p = 0; p < kBPer; ++p) {
    const int idx = (p * kT) + tid;
    const int t = token_of(idx / BK);
    b_ptr[p] = idx < kBUnits && t < static_cast<int>(batch)
                   ? x + (static_cast<std::size_t>(t) * k)
                   : nullptr;
  }
  uint4 a_codes[kAPer];
  std::uint32_t a_scales[kAPer];
  uint4 b_data[kBPer][4];

  const auto fetch_stage = [&](int kb0) {
#pragma unroll
    for (int p = 0; p < kAPer; ++p) {
      const int kb = kb0 + (((p * kT) + tid) % BK);
      const bool live = a_live[p] && kb < num_kb;
      const auto kb_live = static_cast<std::size_t>(live ? kb : (num_kb - 1));
      a_codes[p] =
          *reinterpret_cast<const uint4*>(a_codes_ptr[p] + kb_live * 16);
      const std::uint32_t s =
          *reinterpret_cast<const std::uint16_t*>(a_scale_ptr[p] + kb_live * 2);
      a_scales[p] = live ? s : 0U;
    }
#pragma unroll
    for (int p = 0; p < kBPer; ++p) {
      const int kb = kb0 + (((p * kT) + tid) % BK);
      if (b_ptr[p] != nullptr && kb < num_kb) {
        const auto* src = reinterpret_cast<const uint4*>(b_ptr[p] + (kb * 32));
#pragma unroll
        for (int c = 0; c < 4; ++c) {
          b_data[p][c] = src[c];
        }
      } else {
#pragma unroll
        for (int c = 0; c < 4; ++c) {
          b_data[p][c] = make_uint4(0u, 0u, 0u, 0u);
        }
      }
    }
  };

  const auto commit_stage = [&]() {
#pragma unroll
    for (int p = 0; p < kAPer; ++p) {
      const int idx = (p * kT) + tid;
      if (idx >= kAUnits) {
        break;
      }
      const int row = idx / BK;
      const int kk = idx % BK;
      uint4 chunk[4];
      DecodeNvfp4Block(a_codes[p], a_scales[p], chunk);
#pragma unroll
      for (int c = 0; c < 4; ++c) {
        s_a[kk][row][swizzle(row, c)] = chunk[c];
      }
    }
#pragma unroll
    for (int p = 0; p < kBPer; ++p) {
      const int idx = (p * kT) + tid;
      if (idx >= kBUnits) {
        break;
      }
      const int t = idx / BK;
      const int kk = idx % BK;
#pragma unroll
      for (int c = 0; c < 4; ++c) {
        s_b[kk][t][swizzle(t, c)] = b_data[p][c];
      }
    }
  };

  v8f acc[kWaveRowTiles][kWaveTokTiles];
  v8f acc_high[kTwoChains ? kWaveRowTiles : 1][kTwoChains ? kWaveTokTiles : 1];
#pragma unroll
  for (int i = 0; i < kWaveRowTiles; ++i) {
#pragma unroll
    for (int j = 0; j < kWaveTokTiles; ++j) {
      acc[i][j] = v8f{0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F};
      if constexpr (kTwoChains) {
        acc_high[i][j] = acc[i][j];
      }
    }
  }

  fetch_stage(0);
  for (int kb0 = 0; kb0 < num_kb; kb0 += BK) {
    commit_stage();
    __syncthreads();
    if (kb0 + BK < num_kb) {
      fetch_stage(kb0 + BK);
    }
    __builtin_amdgcn_sched_barrier(0);
#pragma unroll
    for (int kb = 0; kb < BK; ++kb) {
      v16h a_lo[kWaveRowTiles];
      v16h a_hi[kWaveRowTiles];
#pragma unroll
      for (int i = 0; i < kWaveRowTiles; ++i) {
        const int row = (((wave_row * kWaveRowTiles) + i) * 16) + sub_lane;
        uint4 c[4];
#pragma unroll
        for (int q = 0; q < 4; ++q) {
          c[q] = s_a[kb][row][swizzle(row, q)];
        }
        __builtin_memcpy(&a_lo[i], &c[0], 32);
        __builtin_memcpy(&a_hi[i], &c[2], 32);
      }
#pragma unroll
      for (int j = 0; j < kWaveTokTiles; ++j) {
        const int t = (((wave_tok * kWaveTokTiles) + j) * 16) + sub_lane;
        uint4 c[4];
#pragma unroll
        for (int q = 0; q < 4; ++q) {
          c[q] = s_b[kb][t][swizzle(t, q)];
        }
        v16h b_lo;
        v16h b_hi;
        __builtin_memcpy(&b_lo, &c[0], 32);
        __builtin_memcpy(&b_hi, &c[2], 32);
#pragma unroll
        for (int i = 0; i < kWaveRowTiles; ++i) {
          if constexpr (kTwoChains) {
            acc[i][j] = Wmma(a_lo[i], b_lo, acc[i][j]);
            acc_high[i][j] = Wmma(a_hi[i], b_hi, acc_high[i][j]);
          } else {
            acc[i][j] = Wmma(a_lo[i], b_lo, acc[i][j]);
            acc[i][j] = Wmma(a_hi[i], b_hi, acc[i][j]);
          }
        }
      }
    }
    __syncthreads();
  }

  if constexpr (kTwoChains) {
#pragma unroll
    for (int i = 0; i < kWaveRowTiles; ++i) {
#pragma unroll
      for (int j = 0; j < kWaveTokTiles; ++j)
        acc[i][j] += acc_high[i][j];
    }
  }

  // Element l of lane (sub_lane, half_id) in a 16 x 16 result tile is row
  // 2l + half_id, token sub_lane.
  if constexpr (kGeGlu) {
    static_assert(kWaveRowTiles == 2 || kWaveRowTiles == 4);
    constexpr int kGateTiles = kWaveRowTiles / 2;
    constexpr int kOuts = 16 * kGateTiles;  // GeGLU outputs per wave
    constexpr int kPerLane = kOuts / 2;     // binary16 stored per lane
    constexpr unsigned kStride = 36;
    static_assert(WM * WN * 16 * kStride * sizeof(float) <= sizeof(s_lds));
    float* scratch = reinterpret_cast<float*>(s_lds) + wave_id * 16 * kStride;
    const std::size_t half_m = m / 2;
    const std::size_t r0 =
        static_cast<std::size_t>(r_block / 2) + wave_row * kOuts;
    if (r0 >= half_m) {
      return;
    }
    // The segment scales of this wave's outputs: gate rows r0.., up rows
    // half_m + r0..
    float sg[kGateTiles][8];
    float su[kGateTiles][8];
#pragma unroll
    for (int t = 0; t < kGateTiles; ++t) {
#pragma unroll
      for (int l = 0; l < 8; ++l) {
        const std::size_t o = r0 + 16 * t + 2 * l + half_id;
        sg[t][l] = row_scale[o];
        su[t][l] = row_scale[half_m + o];
      }
    }
#pragma unroll
    for (int j = 0; j < kWaveTokTiles; ++j) {
#pragma unroll
      for (int l = 0; l < 8; ++l) {
#pragma unroll
        for (int t = 0; t < kGateTiles; ++t) {
          scratch[sub_lane * kStride + 16 * t + 2 * l + half_id] =
              Nvfp4GeGluValue(acc[t][j][l] * sg[t][l],
                              acc[t + kGateTiles][j][l] * su[t][l]);
        }
      }
      __builtin_amdgcn_wave_barrier();
      const int tok_l = lane_id >> 1;
      const int col = (lane_id & 1) * kPerLane;
      const std::size_t tok = static_cast<std::size_t>(
          token_of(((wave_tok * kWaveTokTiles) + j) * 16 + tok_l));
      if (tok < batch) {
        __half h[kPerLane];
#pragma unroll
        for (int v = 0; v < kPerLane; ++v) {
          h[v] = Nvfp4HalfOf(scratch[tok_l * kStride + col + v]);
        }
        uint4 out_words[kPerLane / 8];
        __builtin_memcpy(out_words, h, sizeof(out_words));
        auto* dst = reinterpret_cast<uint4*>(out_half + tok * half_m + r0 +
                                             static_cast<std::size_t>(col));
#pragma unroll
        for (int q = 0; q < kPerLane / 8; ++q) {
          dst[q] = out_words[q];
        }
      }
      __builtin_amdgcn_wave_barrier();
    }
    return;
  }

  constexpr unsigned kOutputStride = 36;
  static_assert(WM * WN * 16 * kOutputStride * sizeof(float) <=
                sizeof(s_lds));
  static_assert(kWaveRowTiles % 2 == 0, "the epilogue pairs row tiles");
  float* tile_scratch =
      reinterpret_cast<float*>(s_lds) + wave_id * 16 * kOutputStride;
  const int tok_l = lane_id >> 1;
  const int row_l = (lane_id & 1) * 16;
#pragma unroll
  for (int i = 0; i < kWaveRowTiles; i += 2) {
    const std::size_t r0 =
        static_cast<std::size_t>(r_block) +
        static_cast<std::size_t>((((wave_row * kWaveRowTiles) + i) * 16));
    // This lane stores rows r0 + row_l .. + 15 of one token.
    float rs[16];
    const bool full_rows = r0 + 32 <= m;
    if (full_rows) {
      const auto* src = reinterpret_cast<const float4*>(
          row_scale + r0 + static_cast<std::size_t>(row_l));
#pragma unroll
      for (int q = 0; q < 4; ++q) {
        const float4 v = src[q];
        rs[4 * q] = v.x;
        rs[4 * q + 1] = v.y;
        rs[4 * q + 2] = v.z;
        rs[4 * q + 3] = v.w;
      }
    } else {
#pragma unroll
      for (int q = 0; q < 16; ++q) {
        const std::size_t r = r0 + static_cast<std::size_t>(row_l + q);
        rs[q] = r < m ? row_scale[r] : 0.0F;
      }
    }
#pragma unroll
    for (int j = 0; j < kWaveTokTiles; ++j) {
#pragma unroll
      for (int l = 0; l < 8; ++l) {
        tile_scratch[(sub_lane * kOutputStride) + (2 * l) + half_id] =
            acc[i][j][l];
        tile_scratch[(sub_lane * kOutputStride) + 16 + (2 * l) + half_id] =
            acc[i + 1][j][l];
      }
      __builtin_amdgcn_wave_barrier();
      const std::size_t t0 = static_cast<std::size_t>(
          token_of(((wave_tok * kWaveTokTiles) + j) * 16));
      const std::size_t tok = t0 + static_cast<std::size_t>(tok_l);
      const float* src = tile_scratch + (tok_l * kOutputStride) + row_l;
      if (tok < batch && full_rows && ((tok * m) % 4 == 0)) {
        auto* dst = reinterpret_cast<float4*>(y + (tok * m) + r0 +
                                              static_cast<std::size_t>(row_l));
#pragma unroll
        for (int q = 0; q < 4; ++q) {
          dst[q] = make_float4(src[4 * q] * rs[4 * q],
                               src[4 * q + 1] * rs[4 * q + 1],
                               src[4 * q + 2] * rs[4 * q + 2],
                               src[4 * q + 3] * rs[4 * q + 3]);
        }
      } else if (tok < batch) {
#pragma unroll
        for (int q = 0; q < 16; ++q) {
          const std::size_t r = r0 + static_cast<std::size_t>(row_l + q);
          if (r < m) {
            y[(tok * m) + r] = src[q] * rs[q];
          }
        }
      }
      __builtin_amdgcn_wave_barrier();
    }
  }
}

__global__ void Nvfp4DecodeHalfKernel(const std::uint8_t* __restrict__ packed,
                                      const std::uint8_t* __restrict__ scales,
                                      __half* __restrict__ out,
                                      std::size_t blocks) {
  // One thread per 32-element block (16 packed bytes, two scale bytes).
  const std::size_t b =
      blockIdx.x * static_cast<std::size_t>(blockDim.x) + threadIdx.x;
  if (b >= blocks) {
    return;
  }
  const uint4 codes = reinterpret_cast<const uint4*>(packed)[b];
  const std::uint32_t s =
      reinterpret_cast<const std::uint16_t*>(scales)[b];
  uint4 chunk[4];
  DecodeNvfp4Block(codes, s, chunk);
  auto* dst = reinterpret_cast<uint4*>(out) + b * 4;
#pragma unroll
  for (int c = 0; c < 4; ++c) {
    dst[c] = chunk[c];
  }
}

__global__ void CountNanScalesKernel(const std::uint8_t* __restrict__ scales,
                                     std::size_t count,
                                     std::uint32_t* __restrict__ nan_count) {
  std::uint32_t local = 0;
  for (std::size_t i =
           blockIdx.x * static_cast<std::size_t>(blockDim.x) + threadIdx.x;
       i < count; i += static_cast<std::size_t>(gridDim.x) * blockDim.x) {
    local += (scales[i] & 0x7FU) == 0x7FU ? 1U : 0U;
  }
  if (local != 0) {
    atomicAdd(nan_count, local);
  }
}

template<int BM, int BN, int BK, int WM, int WN, int kRowGroup,
         bool kTwoChains>
void LaunchNvfp4(const void* packed, const void* scales, const float* row_scale,
                 const __half* x, float* out, std::size_t batch, std::size_t m,
                 std::size_t k, hipStream_t stream) {
  const dim3 grid(static_cast<unsigned int>((batch + BN - 1) / BN),
                  static_cast<unsigned int>((m + BM - 1) / BM));
  hipLaunchKernelGGL(
      (Nvfp4F16GEMMKernel<BM, BN, BK, WM, WN, kRowGroup, kTwoChains>), grid,
      dim3(32 * WM * WN), 0, stream, static_cast<const std::uint8_t*>(packed),
      static_cast<const std::uint8_t*>(scales), row_scale, x, out, batch, m, k,
      nullptr);
}

}  // namespace

bool Nvfp4F16Gemm(const void* packed, const void* scales,
                  const float* row_scale, const __half* x, float* out,
                  std::size_t batch, std::size_t m, std::size_t k,
                  hipStream_t stream, Nvfp4Plan plan) {
  if (m == 0 || batch == 0 || k == 0 || k % 32 != 0 || packed == nullptr ||
      scales == nullptr || row_scale == nullptr) {
    return false;
  }
  if (plan == Nvfp4Plan::kAuto) {
    // The fastest bitwise (two-chain) plan measured on Karpo's 4096-row
    // projections (evidence/gpu/e2-nvfp4-gemm.json); seven-tile walks only
    // where the row tiles divide by seven.
    plan = Nvfp4Plan::kRows256Tokens64Walk7;
  }
  switch (plan) {
    case Nvfp4Plan::kRows256Tokens128Walk7:
      if (((m + 255) / 256) % 7 == 0) {
        LaunchNvfp4<256, 128, 2, 8, 2, 7, true>(packed, scales, row_scale, x,
                                                 out, batch, m, k, stream);
        return true;
      }
      [[fallthrough]];
    case Nvfp4Plan::kRows256Tokens128:
      LaunchNvfp4<256, 128, 2, 8, 2, 1, true>(packed, scales, row_scale, x,
                                               out, batch, m, k, stream);
      return true;
    case Nvfp4Plan::kRows256Tokens64Walk7:
      if (((m + 255) / 256) % 7 == 0) {
        LaunchNvfp4<256, 64, 2, 8, 1, 7, true>(packed, scales, row_scale, x,
                                                out, batch, m, k, stream);
        return true;
      }
      [[fallthrough]];
    case Nvfp4Plan::kRows256Tokens64:
      LaunchNvfp4<256, 64, 2, 8, 1, 1, true>(packed, scales, row_scale, x, out,
                                              batch, m, k, stream);
      return true;
    case Nvfp4Plan::kRows256Tokens64Waves4x2Walk7:
      if (((m + 255) / 256) % 7 == 0) {
        LaunchNvfp4<256, 64, 2, 4, 2, 7, true>(packed, scales, row_scale, x,
                                                out, batch, m, k, stream);
        return true;
      }
      [[fallthrough]];
    case Nvfp4Plan::kRows256Tokens64Waves4x2:
      LaunchNvfp4<256, 64, 2, 4, 2, 1, true>(packed, scales, row_scale, x, out,
                                              batch, m, k, stream);
      return true;
    case Nvfp4Plan::kOneChainRows256Walk7:
      if (((m + 255) / 256) % 7 == 0) {
        LaunchNvfp4<256, 128, 2, 8, 1, 7, false>(packed, scales, row_scale, x,
                                                  out, batch, m, k, stream);
        return true;
      }
      [[fallthrough]];
    case Nvfp4Plan::kOneChainRows256:
      LaunchNvfp4<256, 128, 1, 4, 2, 1, false>(packed, scales, row_scale, x,
                                                out, batch, m, k, stream);
      return true;
    default:
      LaunchNvfp4<128, 128, 2, 2, 4, 1, true>(packed, scales, row_scale, x,
                                               out, batch, m, k, stream);
      return true;
  }
}

bool Nvfp4F16GeGluGemm(const void* packed, const void* scales,
                       const float* row_scale, const __half* x, __half* out,
                       std::size_t batch, std::size_t m, std::size_t k,
                       hipStream_t stream, Nvfp4Plan plan) {
  if (batch < 96 || m == 0 || m % 64 != 0 || k == 0 || k % 32 != 0 ||
      out == nullptr || packed == nullptr || scales == nullptr ||
      row_scale == nullptr) {
    return false;
  }
  const auto launch = [&]<int BM, int BN, int BK, int WM, int WN, int kWalk,
                           bool kTwo>() {
    const dim3 grid(static_cast<unsigned int>((batch + BN - 1) / BN),
                    static_cast<unsigned int>((m / 2 + BM / 2 - 1) / (BM / 2)));
    if (kWalk != 1 && grid.y % kWalk != 0) {
      return false;
    }
    hipLaunchKernelGGL(
        (Nvfp4F16GEMMKernel<BM, BN, BK, WM, WN, kWalk, kTwo, true>), grid,
        dim3(32 * WM * WN), 0, stream,
        static_cast<const std::uint8_t*>(packed),
        static_cast<const std::uint8_t*>(scales), row_scale, x, nullptr, batch,
        m, k, out);
    return true;
  };
  switch (plan) {
    case Nvfp4Plan::kOneChainRows256:
    case Nvfp4Plan::kOneChainRows256Walk7:
      return launch.template operator()<256, 128, 1, 4, 2, 1, false>();
    case Nvfp4Plan::kRows256Tokens128Walk7:
      if (launch.template operator()<256, 128, 2, 8, 2, 7, true>()) {
        return true;
      }
      [[fallthrough]];
    case Nvfp4Plan::kRows256Tokens128:
      return launch.template operator()<256, 128, 2, 8, 2, 1, true>();
    case Nvfp4Plan::kRows256Tokens64Walk7:
      if (launch.template operator()<256, 64, 2, 8, 1, 7, true>()) {
        return true;
      }
      [[fallthrough]];
    case Nvfp4Plan::kRows256Tokens64:
      return launch.template operator()<256, 64, 2, 8, 1, 1, true>();
    default:
      return launch.template operator()<128, 128, 2, 2, 4, 1, true>();
  }
}

bool Nvfp4DecodeHalf(const void* packed, const void* scales, __half* out,
                     std::size_t rows, std::size_t k, hipStream_t stream) {
  if (rows == 0 || k == 0 || k % 32 != 0) {
    return false;
  }
  const std::size_t blocks = rows * (k / 32);
  hipLaunchKernelGGL(Nvfp4DecodeHalfKernel,
                     dim3(static_cast<unsigned int>((blocks + 255) / 256)),
                     dim3(kThreads), 0, stream,
                     static_cast<const std::uint8_t*>(packed),
                     static_cast<const std::uint8_t*>(scales), out, blocks);
  return true;
}

void CountNvfp4NanScales(const void* scales, std::size_t count,
                         std::uint32_t* nan_count, hipStream_t stream) {
  if (count == 0) {
    return;
  }
  const std::size_t blocks = (count + kThreads - 1) / kThreads;
  hipLaunchKernelGGL(
      CountNanScalesKernel,
      dim3(static_cast<unsigned int>(blocks < 1024 ? blocks : 1024)),
      dim3(kThreads), 0, stream, static_cast<const std::uint8_t*>(scales),
      count, nan_count);
}

}  // namespace reax::gemma::native_donor::rocm
