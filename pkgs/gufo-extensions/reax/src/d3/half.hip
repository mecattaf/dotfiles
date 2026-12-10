// SPDX-License-Identifier: MIT
// 16-bit multiplies. Copied from Gufo's internal (not extension API)
// src/families/qwen/kernels/prefill_fp16.hip at f81a286 (MIT, Copyright (c)
// 2026 gufo contributors) and cut down to what this model uses: Q8_0, Q4_K,
// Q5_K and Q6_K weights and the 256x256 tile Gufo picks for them. The block
// layouts come from src/families/qwen/hip_common/quant_ops.hpp at the same
// revision; Gufo derives them from ggml-org/llama.cpp (MIT). Weights are
// scaled in FP32, rounded to FP16, multiplied by FP16 inputs and summed in
// FP32.
// SubBytes, RowBytes and the 16-byte loads are rewritten, not copied.
#include <hip/hip_fp16.h>
#include <hip/hip_runtime.h>

#include <cstdint>
#include <stdexcept>
#include <type_traits>

#include "half.hpp"

namespace reax::d3 {
namespace {

using v16h = __attribute__((__vector_size__(16 * sizeof(_Float16)))) _Float16;
using v8f = __attribute__((__vector_size__(8 * sizeof(float)))) float;

using gufo::core::GgmlType;

// GGUF weight blocks, as llama.cpp stores them.
struct Q8_0Block {
  __half d;
  std::int8_t qs[32];
};
struct Q4KBlock {
  __half d, dmin;
  std::uint8_t scales[12];
  std::uint8_t qs[128];
};
struct Q5KBlock {
  __half d, dmin;
  std::uint8_t scales[12];
  std::uint8_t qh[32];
  std::uint8_t qs[128];
};
struct Q6KBlock {
  std::uint8_t ql[128];
  std::uint8_t qh[64];
  std::int8_t scales[16];
  __half d;
};
static_assert(sizeof(Q8_0Block) == 34 && sizeof(Q4KBlock) == 144 &&
              sizeof(Q5KBlock) == 176 && sizeof(Q6KBlock) == 210);

// Bytes in one weight row of k numbers.
std::size_t RowBytes(GgmlType type, std::size_t k) {
  switch (type) {
    case GgmlType::kQ8_0:
      return k / 32 * sizeof(Q8_0Block);
    case GgmlType::kQ4_K:
      return k / 256 * sizeof(Q4KBlock);
    case GgmlType::kQ5_K:
      return k / 256 * sizeof(Q5KBlock);
    case GgmlType::kQ6_K:
      return k / 256 * sizeof(Q6KBlock);
    case GgmlType::kBF16:
      return k * 2;
    default:
      return 0;
  }
}

// One 16-number piece of a weight row as stored: the raw bytes and the scales
// that go with them. Fetched early, unpacked (Unpack) just before use.
template<GgmlType Type>
struct RawWeights {
  std::uint32_t low[4],
      high[Type == GgmlType::kQ5_K || Type == GgmlType::kQ6_K ||
                   Type == GgmlType::kBF16
               ? 4
               : 1];
  __half d, dmin;
  unsigned sc0, sc1, sc2, sub;
  int signed_scale;
};

// The 16 numbers as small whole numbers q; each weight is q * scale - offset.
struct Unpacked {
  union {
    std::int8_t q[16];
    std::uint32_t w[4];
  };
  float scale, offset;
};

// Subtracts bias from each of four bytes at once.
__device__ __forceinline__ std::uint32_t SubBytes(std::uint32_t v,
                                                  std::uint32_t bias) {
  return ((v | 0x80808080U) - bias) ^ 0x80808080U;
}

// Loads the sub-th 16-number piece of the row starting at row.
template<GgmlType Type>
__device__ __forceinline__ RawWeights<Type> LoadRaw(const void* row,
                                                    unsigned sub) {
  RawWeights<Type> r{};
  r.sub = sub;
  const unsigned sb = (sub / 2) % 8, lane = (sub % 2) * 16;
  if constexpr (Type == GgmlType::kBF16) {
    const auto* p = static_cast<const std::uint8_t*>(row) + sub * 32;
    __builtin_memcpy(r.low, p, 16);
    __builtin_memcpy(r.high, p + 16, 16);
  } else if constexpr (Type == GgmlType::kQ8_0) {
    const auto& b = static_cast<const Q8_0Block*>(row)[sub / 2];
    r.d = b.d;
    __builtin_memcpy(r.low, b.qs + lane, 16);
  } else if constexpr (Type == GgmlType::kQ4_K || Type == GgmlType::kQ5_K) {
    using Block =
        std::conditional_t<Type == GgmlType::kQ5_K, Q5KBlock, Q4KBlock>;
    const auto& b = static_cast<const Block*>(row)[sub / 16];
    r.d = b.d;
    r.dmin = b.dmin;
    r.sc0 = b.scales[sb & 3];
    r.sc1 = b.scales[(sb & 3) + 4];
    r.sc2 = b.scales[(sb & 3) + 8];
    __builtin_memcpy(r.low, b.qs + (sb / 2) * 32 + lane, 16);
    if constexpr (Type == GgmlType::kQ5_K)
      __builtin_memcpy(r.high, b.qh + lane, 16);
  } else {
    static_assert(Type == GgmlType::kQ6_K);
    const auto& b = static_cast<const Q6KBlock*>(row)[sub / 16];
    const unsigned half = sb / 4, segment = sb % 4;
    r.d = b.d;
    r.signed_scale = b.scales[half * 8 + segment * 2 + (sub % 2)];
    __builtin_memcpy(r.low, b.ql + half * 64 + (segment % 2) * 32 + lane, 16);
    __builtin_memcpy(r.high, b.qh + half * 32 + lane, 16);
  }
  return r;
}

template<GgmlType Type>
__device__ __forceinline__ Unpacked Unpack(const RawWeights<Type>& r) {
  Unpacked q;
  q.offset = 0;
  const unsigned sb = (r.sub / 2) % 8;
  if constexpr (Type == GgmlType::kQ8_0) {
    __builtin_memcpy(q.w, r.low, 16);
    q.scale = __half2float(r.d);
  } else if constexpr (Type == GgmlType::kQ4_K || Type == GgmlType::kQ5_K) {
    // Six-bit scale and minimum per 32 numbers, packed into 12 bytes.
    const unsigned mask = 0U - (sb >> 2), lo = r.sc0 & 63,
                   up = (r.sc2 & 15) | ((r.sc0 >> 6) << 4), lm = r.sc1 & 63,
                   um = (r.sc2 >> 4) | ((r.sc1 >> 6) << 4);
    q.scale = __half2float(r.d) * static_cast<float>(lo ^ ((lo ^ up) & mask));
    q.offset =
        __half2float(r.dmin) * static_cast<float>(lm ^ ((lm ^ um) & mask));
#pragma unroll
    for (unsigned i = 0; i < 4; ++i) {
      q.w[i] = (r.low[i] >> (4 * (sb & 1))) & 0x0f0f0f0f;
      if constexpr (Type == GgmlType::kQ5_K)
        q.w[i] |= ((r.high[i] >> sb) & 0x01010101) << 4;
    }
  } else {
    // Six bits per number, centred on 32; a signed scale per 16 numbers.
    q.scale = __half2float(r.d) * static_cast<float>(r.signed_scale);
    const unsigned seg = sb % 4;
#pragma unroll
    for (unsigned i = 0; i < 4; ++i)
      q.w[i] = SubBytes(((r.low[i] >> (seg >= 2 ? 4 : 0)) & 0x0f0f0f0f) |
                            (((r.high[i] >> (2 * seg)) & 0x03030303) << 4),
                        0x20202020);
  }
  return q;
}

// Keeps the FP32 rounding before the FP16 one, as Gufo does. The empty asm
// stops the compiler merging this conversion into the step that made value,
// which changes rare halfway values. It emits no instruction; keep it.
__device__ __forceinline__ __half RoundActivation(float value) {
  asm volatile("" : "+v"(value));
  return __float2half_rn(value);
}

// Permute 16-byte halves and the shared-memory row to avoid bank conflicts.
__device__ __forceinline__ v16h LoadSwizzled(const short* p) {
  union {
    v16h f;
    uint4 q[2];
  } bits;
  const unsigned row = threadIdx.x & 15, shift = (row ^ (row >> 2)) & 1;
  bits.q[0] = reinterpret_cast<const uint4*>(p)[shift];
  bits.q[1] = reinterpret_cast<const uint4*>(p)[shift ^ 1];
  return bits.f;
}
__device__ __forceinline__ void StoreSwizzled(short* p, uint4 lo, uint4 hi,
                                              unsigned row) {
  const unsigned shift = (row ^ (row >> 2)) & 1;
  reinterpret_cast<uint4*>(p)[shift] = lo;
  reinterpret_cast<uint4*>(p)[shift ^ 1] = hi;
}

// y[token][row] = sum over k of w[row][k] * x[token][k]. With SwiGLU, y is
// FP16 silu(gate) * that sum instead. k must be a
// multiple of 64 for Q8_0 and BF16, and of 256 for the K formats.
// Tiles of BM rows x BM tokens, BM * 4 threads. Every output gets the same
// steps over k whatever the tile, so both sizes give identical answers.
// With lora_b (BF16, [m][lora_k]), y also gets lora_b times lora_x (FP16,
// [batch][lora_k]): the locate adapter's B, summed apart and added at the
// end, as a second multiply adding into y would.
template<GgmlType Type, bool SwiGLU, int BM = 256, bool Lora = false>
__launch_bounds__(BM * 4) __global__
    void HalfGemm(const void* __restrict__ w, const short* __restrict__ x,
                  float* __restrict__ y, int batch, int m, int k,
                  const float* __restrict__ gate, std::size_t row_bytes,
                  const void* __restrict__ lora_b,
                  const short* __restrict__ lora_x, int lora_k) {
  // 256 rows x 256 tokens per block, 8 x 4 waves, 4 steps of 16 per load;
  // or 64 x 64, 4 x 2 waves, for weights with few rows.
  constexpr int BN = BM, BK = 4, WN = BM == 256 ? 4 : 2;
  constexpr int RW = BM * BK / 32 / WN;  // waves along the rows
  constexpr int WRS = BM / 16 / RW, WTS = BN / 16 / WN;
  __shared__ short s_a[BK][BM / 16][16][16];
  __shared__ short s_b[BK][BN / 16][16][16];

  const int tid = static_cast<int>(threadIdx.x), wave = tid / 32,
            lane = tid % 32, sl = lane & 15, wr = wave / WN, wt = wave % WN;

  // Groups of 8 row tiles walk the tokens together, so inputs are reused.
  const unsigned first = (blockIdx.y >> 3) << 3,
                 within = (blockIdx.y & 7) * gridDim.x + blockIdx.x,
                 rows = min(8U, gridDim.y - first);
  const int r_block = static_cast<int>(first + within % rows) * BM,
            t_block = static_cast<int>(within / rows) * BN;

  // Each thread loads one 16-wide piece of one weight row and one token.
  // Rows and tokens past the end read the last one; the store skips them.
  const int row = tid / BK, ks = tid % BK, placed = row ^ ks;
  const auto* w_row =
      static_cast<const std::uint8_t*>(w) +
      static_cast<std::size_t>(min(r_block + row, m - 1)) * row_bytes;
  const short* x_row =
      x + static_cast<std::size_t>(min(t_block + row, batch - 1)) * k;

  // Adds weights times inputs, length long, to sums, 16 at a time in order.
  const auto accumulate = [&]<GgmlType T>(const std::uint8_t* weights,
                                          const short* inputs, int length,
                                          v8f(&sums)[WRS][WTS]) {
    RawWeights<T> raw;
    uint4 input[2];
    const auto fetch = [&](int ks0) {
      const int kk = ks0 + ks;
      raw = LoadRaw<T>(weights, kk);
      const short* src = inputs + static_cast<std::size_t>(kk) * 16;
      input[0] = *reinterpret_cast<const uint4*>(src);
      input[1] = *reinterpret_cast<const uint4*>(src + 8);
    };
    const auto commit = [&]() {
      union {
        v16h f;
        uint4 u[2];
      } packed;
      if constexpr (T == GgmlType::kBF16) {
        // BF16 is the top half of an FP32, so widening is exact; FP16 then
        // rounds only weights below about 6e-5.
        union {
          std::uint32_t w[8];
          std::uint16_t h[16];
        } bits;
        __builtin_memcpy(bits.w, raw.low, 16);
        __builtin_memcpy(bits.w + 4, raw.high, 16);
#pragma unroll
        for (int j = 0; j < 16; ++j)
          packed.f[j] = static_cast<_Float16>(
              __uint_as_float(static_cast<std::uint32_t>(bits.h[j]) << 16));
      } else {
        const Unpacked q = Unpack<T>(raw);
#pragma unroll
        for (int j = 0; j < 16; ++j)
          // Q8_0 has no offset; a bare multiply keeps 8-bit answers
          // byte-identical.
          packed.f[j] = static_cast<_Float16>(
              T == GgmlType::kQ8_0
                  ? __fmul_rn(q.scale, static_cast<float>(q.q[j]))
                  : __fsub_rn(__fmul_rn(q.scale, static_cast<float>(q.q[j])),
                              q.offset));
      }
      StoreSwizzled(&s_a[ks][placed / 16][placed % 16][0], packed.u[0],
                    packed.u[1], row);
      StoreSwizzled(&s_b[ks][placed / 16][placed % 16][0], input[0], input[1],
                    row);
    };

    const int ksteps = length / 16;
    fetch(0);
    for (int ks0 = 0; ks0 < ksteps; ks0 += BK) {
      commit();
      __syncthreads();
      if (ks0 + BK < ksteps)
        fetch(ks0 + BK);
#pragma unroll
      for (int s = 0; s < BK; ++s) {
        // A struct per fragment keeps clang from merging them into one vector.
        struct Fragment {
          v16h v;
        } a[WRS];
#pragma unroll
        for (int i = 0; i < WRS; ++i)
          a[i].v = LoadSwizzled(&s_a[s][(wr * WRS) + i][sl ^ s][0]);
#pragma unroll
        for (int j = 0; j < WTS; ++j) {
          const v16h b = LoadSwizzled(&s_b[s][(wt * WTS) + j][sl ^ s][0]);
#pragma unroll
          for (int i = 0; i < WRS; ++i)
            sums[i][j] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(b, a[i].v,
                                                                    sums[i][j]);
        }
      }
      __syncthreads();
    }
  };
  v8f acc[WRS][WTS] = {};
  accumulate.template operator()<Type>(w_row, x_row, k, acc);
  if constexpr (Lora) {
    v8f extra[WRS][WTS] = {};
    accumulate.template operator()<GgmlType::kBF16>(
        static_cast<const std::uint8_t*>(lora_b) +
            static_cast<std::size_t>(min(r_block + row, m - 1)) * lora_k * 2,
        lora_x +
            static_cast<std::size_t>(min(t_block + row, batch - 1)) * lora_k,
        lora_k, extra);
#pragma unroll
    for (int i = 0; i < WRS; ++i)
#pragma unroll
      for (int j = 0; j < WTS; ++j)
#pragma unroll
        for (int l = 0; l < 8; ++l)
          acc[i][j][l] = __fadd_rn(acc[i][j][l], extra[i][j][l]);
  }

  const int hi = lane / 16;
#pragma unroll
  for (int i = 0; i < WRS; ++i) {
#pragma unroll
    for (int j = 0; j < WTS; ++j) {
      const int r = r_block + ((wr * WRS + i) * 16) + sl;
      const int t0 = t_block + ((wt * WTS + j) * 16);
#pragma unroll
      for (int l = 0; l < 8; ++l) {
        const int token = t0 + 2 * l + hi;
        if (r >= m || token >= batch)
          continue;
        const std::size_t at = std::size_t(token) * m + r;
        if constexpr (SwiGLU) {
          const float g = gate[at];
          const float sig = 1.0F / (1.0F + expf(-g));
          reinterpret_cast<__half*>(y)[at] =
              RoundActivation(__fmul_rn(g * sig, acc[i][j][l]));
        } else {
          y[at] = acc[i][j][l];
        }
      }
    }
  }
}

// x += add (when given), then out = FP16 of RMS-normalised x times weight.
__global__ void HalfNorm(float* x, const float* add, const float* weight,
                         __half* out, std::size_t dim, float eps) {
  const std::size_t base = blockIdx.x * dim, tid = threadIdx.x;
  float sum_sq = 0;
  for (std::size_t i = tid; i < dim; i += 256) {
    const float v = add ? __fadd_rn(x[base + i], add[base + i]) : x[base + i];
    sum_sq += v * v;
  }
  __shared__ float sums[256];
  sums[tid] = sum_sq;
  __syncthreads();
  for (unsigned stride = 128; stride; stride /= 2) {
    if (tid < stride)
      sums[tid] += sums[tid + stride];
    __syncthreads();
  }
  const float inv = rsqrtf(sums[0] / static_cast<float>(dim) + eps);
  for (std::size_t i = tid; i < dim; i += 256) {
    const float v = add ? __fadd_rn(x[base + i], add[base + i]) : x[base + i];
    x[base + i] = v;
    out[base + i] = RoundActivation(__fmul_rn(v * inv, weight[i]));
  }
}

// out = FP16 of x * sigmoid(gate): the attention output gate.
__global__ void Gate(const float* x, const float* gate, __half* out,
                     std::size_t count) {
  const std::size_t i = (blockIdx.x * std::size_t{256}) + threadIdx.x;
  if (i < count)
    out[i] = RoundActivation(x[i] * (1.0F / (1.0F + expf(-gate[i]))));
}

// Recurrent output, one block per head and token: out = FP16 of
// RMS-normalised raw times norm times silu(gate). Same steps and summing
// order as Gufo's LaunchBatchedFusedSSMPostNormGateQuantizeQ8_1 (in
// prefill_quant_gemm.hip at f81a286), which writes 8-bit instead.
__global__ void NormGate(const float* raw, const float* norm, const float* gate,
                         __half* out, std::size_t width, unsigned dim) {
  const std::size_t at = blockIdx.y * width + blockIdx.x * dim + threadIdx.x;
  const unsigned tid = threadIdx.x;
  const float v = tid < dim ? raw[at] : 0.0F;
  float sq = v * v;
  for (int offset = 16; offset > 0; offset >>= 1)
    sq += __shfl_xor(sq, offset);
  __shared__ float wave_sums[4];
  if (tid % 32 == 0)
    wave_sums[tid / 32] = sq;
  __syncthreads();
  if (tid >= dim)
    return;
  const float total = wave_sums[0] + wave_sums[1] + wave_sums[2] + wave_sums[3];
  const float g = gate[at];
  const float sig = 1.0F / (1.0F + expf(-g));
  out[at] =
      RoundActivation(v * rsqrtf(total / static_cast<float>(dim) + 1e-6F) *
                      norm[tid] * (g * sig));
}

}  // namespace

void HalfNormGate(const float* raw, const float* norm, const float* gate,
                  void* out, std::size_t batch, std::size_t heads,
                  std::size_t dim) {
  if (dim != 128)
    throw std::runtime_error("HalfNormGate: heads must be 128 wide");
  NormGate<<<dim3(heads, batch), 128>>>(raw, norm, gate,
                                        static_cast<__half*>(out), heads * dim,
                                        static_cast<unsigned>(dim));
}

void HalfAddNorm(float* x, const float* add, const float* weight, void* out,
                 std::size_t batch, std::size_t dim, float eps) {
  HalfNorm<<<batch, 256>>>(x, add, weight, static_cast<__half*>(out), dim, eps);
}

void HalfGate(const float* x, const float* gate, void* out, std::size_t count) {
  Gate<<<(count + 255) / 256, 256>>>(x, gate, static_cast<__half*>(out), count);
}

namespace {

template<GgmlType Type>
void Launch(const void* w, const void* x, void* y, std::size_t batch,
            std::size_t m, std::size_t k, const float* gate, const void* lora_b,
            const void* lora_x, std::size_t lora_k) {
  const auto* in = static_cast<const short*>(x);
  const auto* adapter_x = static_cast<const short*>(lora_x);
  auto* out = static_cast<float*>(y);
  const int b = static_cast<int>(batch), rows = static_cast<int>(m),
            cols = static_cast<int>(k), rank = static_cast<int>(lora_k);
  const std::size_t row_bytes = RowBytes(Type, k);
  const auto run = [&]<bool SwiGLU, int BM, bool Lora>() {
    const dim3 grid((batch + BM - 1) / BM, (m + BM - 1) / BM);
    HalfGemm<Type, SwiGLU, BM, Lora><<<grid, BM * 4>>>(
        w, in, out, b, rows, cols, gate, row_bytes, lora_b, adapter_x, rank);
  };
  // 64 rows or fewer (the locate adapter's A, the recurrent alpha and beta)
  // use 64-row tiles: a 256-row tile would be mostly empty and leave the GPU
  // idle. The SwiGLU up projection always has many rows.
  const bool narrow = m <= 64;
  if (gate)
    run.template operator()<true, 256, false>();
  else if (lora_b)
    narrow ? run.template operator()<false, 64, true>()
           : run.template operator()<false, 256, true>();
  else
    narrow ? run.template operator()<false, 64, false>()
           : run.template operator()<false, 256, false>();
}

}  // namespace

bool HalfReads(GgmlType type) {
  return type == GgmlType::kQ8_0 || type == GgmlType::kQ4_K ||
         type == GgmlType::kQ5_K || type == GgmlType::kQ6_K ||
         type == GgmlType::kBF16;
}

void HalfMultiply(GgmlType type, const void* w, const void* x, void* y,
                  std::size_t batch, std::size_t m, std::size_t k,
                  const float* gate, const void* lora_b, const void* lora_x,
                  std::size_t lora_k) {
  if (!HalfReads(type))
    throw std::runtime_error(
        "16-bit multiply reads Q8_0, Q4_K, Q5_K, Q6_K and BF16 weights, "
        "not " +
        std::string(gufo::core::ToString(type)));
  const std::size_t block =
      type == GgmlType::kQ8_0 || type == GgmlType::kBF16 ? 64 : 256;
  if (k % block != 0)
    throw std::runtime_error("16-bit multiply: rows of " + std::to_string(k) +
                             " " + std::string(gufo::core::ToString(type)) +
                             " weights must be a multiple of " +
                             std::to_string(block) + " long");
  if (lora_b && gate)
    throw std::runtime_error("16-bit multiply: no adapter with SwiGLU");
  if (lora_b && (!lora_x || lora_k == 0 || lora_k % 64 != 0))
    throw std::runtime_error(
        "16-bit multiply: the adapter needs its input and a rank that is a "
        "multiple of 64");
  switch (type) {
    case GgmlType::kQ8_0:
      return Launch<GgmlType::kQ8_0>(w, x, y, batch, m, k, gate, lora_b, lora_x,
                                     lora_k);
    case GgmlType::kQ4_K:
      return Launch<GgmlType::kQ4_K>(w, x, y, batch, m, k, gate, lora_b, lora_x,
                                     lora_k);
    case GgmlType::kQ5_K:
      return Launch<GgmlType::kQ5_K>(w, x, y, batch, m, k, gate, lora_b, lora_x,
                                     lora_k);
    case GgmlType::kBF16:
      return Launch<GgmlType::kBF16>(w, x, y, batch, m, k, gate, lora_b, lora_x,
                                     lora_k);
    default:
      return Launch<GgmlType::kQ6_K>(w, x, y, batch, m, k, gate, lora_b, lora_x,
                                     lora_k);
  }
}

namespace {

__global__ void Round(const float* x, __half* out, std::size_t count) {
  const std::size_t i = (blockIdx.x * blockDim.x) + threadIdx.x;
  if (i < count)
    out[i] = RoundActivation(x[i]);
}

// The same steps as HalfGemm's SwiGLU store.
__global__ void SwiGLU(const float* gate, const float* up, __half* out,
                       std::size_t count) {
  const std::size_t i = (blockIdx.x * blockDim.x) + threadIdx.x;
  if (i >= count)
    return;
  const float g = gate[i];
  const float sig = 1.0F / (1.0F + expf(-g));
  out[i] = RoundActivation(__fmul_rn(g * sig, up[i]));
}

}  // namespace

void HalfRound(const float* x, void* out, std::size_t count) {
  Round<<<(count + 255) / 256, 256>>>(x, static_cast<__half*>(out), count);
}

void HalfSwiGLU(const float* gate, const float* up, void* out,
                std::size_t count) {
  SwiGLU<<<(count + 255) / 256, 256>>>(gate, up, static_cast<__half*>(out),
                                       count);
}

}  // namespace reax::d3
