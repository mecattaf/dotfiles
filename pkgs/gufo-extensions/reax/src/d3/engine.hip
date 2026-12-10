// SPDX-License-Identifier: MIT
// Derived from pplx-decider-gufo-extension ec304ff66d123e4a65353a1046555012a98ecbcf.
// MIT, Copyright (c) 2026 Conjunction Creature. Donor notices in NOTICE.
// Changes: text-only D3-Ultra shape, prefix-only shared context, trained FP32
// readout, BF16 final readout boundary, no vision/locate/LoRA, no Flash shape.
// The pinned REAX D3 runtime runs 64 layers once; setups.py's 88-layer note
// is stale (qwen_natives.py and PplxEngine._core_gen are authoritative).
#include <hip/hip_bf16.h>
#include <hip/hip_runtime.h>

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <gufo/ext/experimental/hip_utils.hpp>
#include <gufo/ext/experimental/weight_upload.hpp>
#include <gufo/ext/families/qwen/kernels/ops/token.hpp>
#include <gufo/ext/families/qwen/kernels/prefill_quant_gemm.hpp>
#include <map>
#include <stdexcept>
#include <string>

#include "engine.hpp"
#include "artifact.hpp"
#include "half.hpp"


namespace reax::d3 {
namespace {

// D3-Ultra is the same 27B Qwen3.5 hybrid geometry as the donor.
struct Shape27B {
  static constexpr std::size_t kLayers = 64, kHidden = 5120, kFfn = 17408,
                               kHeads = 24, kValueHeads = 48;
};
constexpr std::size_t kKvHeads = 4;
constexpr std::size_t kHeadDim = 256;
constexpr std::size_t kRotary = 64;
constexpr float kRopeTheta = 1e7F;
constexpr float kEps = 1e-6F;
constexpr std::size_t kDim = 128;      // recurrent key and value size
constexpr std::size_t kKeyHeads = 16;  // recurrent
constexpr std::size_t kConv = 4;
template<class S>
constexpr std::size_t AttentionOf = S::kHeads * kHeadDim;
template<class S>
constexpr std::size_t InnerOf = S::kValueHeads * kDim;  // recurrent
template<class S>
constexpr std::size_t QkvOf = (2 * kKeyHeads * kDim) + InnerOf<S>;
// gate_values holds the attention gate or the recurrent gate.
static_assert(AttentionOf<Shape27B> == InnerOf<Shape27B>);
// The pass layout in engine.hpp is sized from the same shape.
static_assert(pass::kHidden == Shape27B::kHidden &&
              pass::kFfn == Shape27B::kFfn &&
              pass::kAttention == AttentionOf<Shape27B> &&
              pass::kKeysValues == kKvHeads * kHeadDim &&
              pass::kValueHeads == Shape27B::kValueHeads &&
              pass::kRecurrentSize == kDim &&
              pass::kInner == InnerOf<Shape27B> &&
              pass::kQkv == QkvOf<Shape27B>);
static_assert(sizeof(gufo::models::qwen::vision::DeviceRope) <=
              pass::kRopeBytes);
static_assert(pass::kFfnChunkRows % pass::kTileRows == 0);


// The same sizes, for code that runs once per load.
struct Sizes {
  std::size_t layers, hidden, ffn, heads, value_heads, attention, inner, qkv;
};
template<class S>
constexpr Sizes SizesOf() {
  return {.layers = S::kLayers,
          .hidden = S::kHidden,
          .ffn = S::kFfn,
          .heads = S::kHeads,
          .value_heads = S::kValueHeads,
          .attention = AttentionOf<S>,
          .inner = InnerOf<S>,
          .qkv = QkvOf<S>};
}

// x[head] *= weight / rms(x[head]), in place. One thread block per head.
__global__ void HeadNorm(float* x, const float* weight) {
  float* row = x + (blockIdx.x * kHeadDim);
  float sum = 0.0F;
  for (std::size_t i = 0; i < kHeadDim; ++i)
    sum += row[i] * row[i];
  const float scale = 1.0F / sqrtf((sum / kHeadDim) + kEps);
  __syncthreads();  // every thread reads the whole row before any writes
  row[threadIdx.x] *= weight[threadIdx.x] * scale;
}

using Half16 = __attribute__((__vector_size__(16 * sizeof(_Float16)))) _Float16;
using Float8 = __attribute__((__vector_size__(8 * sizeof(float)))) float;

// Rounds keys and values to 16 bits, with zeros up to a multiple of 32 tokens.
__global__ void PackKeysValues(const float* k, const float* v, _Float16* keys,
                               _Float16* values, std::size_t tokens,
                               std::size_t padded) {
  constexpr std::size_t kWidth = kKvHeads * kHeadDim;
  const std::size_t i = (blockIdx.x * blockDim.x) + threadIdx.x;
  if (i >= padded * kWidth)
    return;
  const bool live = i < tokens * kWidth;
  keys[i] = live ? static_cast<_Float16>(k[i]) : _Float16{0};
  values[i] = live ? static_cast<_Float16>(v[i]) : _Float16{0};
}

__device__ Half16 LoadHalf16(const _Float16* p) {
  union {
    Half16 all;
    uint4 half[2];
  } u;
  u.half[0] = reinterpret_cast<const uint4*>(p)[0];
  u.half[1] = reinterpret_cast<const uint4*>(p)[1];
  return u.all;
}

// Two-way attention on the GPU's matrix cores, adapted from the DiffusionGemma
// extension's attention.hip (MIT, gufo contributors and
// diffusiongemma-gufo-extension contributors).
//
// A block computes 64 queries of one head and walks the keys 32 at a time, so
// each read of the keys and values serves 64 queries. Wave w holds 16 queries
// (w % 4) and half of the head's 256 columns (w / 4): it computes half of each
// score and half of each result. The running softmax sits in shared memory, so
// no score is ever written to main memory. Inputs and weights have 16 bits;
// scores, sums and results have 32.
template<class S>
__global__ __launch_bounds__(256)
    __attribute__((amdgpu_waves_per_eu(4))) void AttentionKernel(
        const float* query, const _Float16* keys, const _Float16* values,
        float* out, std::size_t tokens, std::size_t padded,
        const int* segments) {
  constexpr std::size_t kHeads = S::kHeads;
  constexpr int kQueries = 64;
  constexpr int kTile = 32;  // keys per step
  constexpr int kSlice = kHeadDim / 2;
  constexpr int kChunks = kSlice / 16;
  constexpr int kLoads = kTile * kHeadDim / 8 / 256;  // 16-byte reads per lane
  // The paddings avoid bank conflicts.
  __shared__ __align__(16) _Float16 k_tile[kTile][kHeadDim + 8];
  __shared__ __align__(16) _Float16 v_tile[kHeadDim][kTile + 8];
  __shared__ __align__(16) _Float16 weights[kQueries][kTile + 8];
  __shared__ float partial[2][kQueries][kTile + 1];
  __shared__ float best[kQueries], sum[kQueries], shrink[kQueries];
  const int tid = threadIdx.x;
  const int lane = tid % 32;
  const int group = (tid / 32) % 4;
  const int part = tid / 128;
  const std::size_t head = blockIdx.y;
  const std::size_t kv_head = head / (kHeads / kKvHeads);
  const std::size_t first = blockIdx.x * kQueries;
  const auto query_row = [&](int q) {
    return ((((first + q) * kHeads) + head) * kHeadDim) + (part * kSlice);
  };
  if (tid < kQueries) {
    best[tid] = -INFINITY;
    sum[tid] = 0.0F;
  }

  Half16 q[kChunks] = {};
  const int own = (group * 16) + (lane % 16);
  if (first + own < tokens)
    for (int c = 0; c < kChunks; ++c)
      for (int i = 0; i < 16; ++i)
        q[c][i] = static_cast<_Float16>(query[query_row(own) + (c * 16) + i]);
  Float8 result[kChunks] = {};

  // The next keys and values load while the current ones are used.
  uint4 k_next[kLoads], v_next[kLoads];
  const auto fetch = [&](std::size_t base) {
    for (int l = 0; l < kLoads; ++l) {
      const int i = (l * 256) + tid;
      const auto at = [&](int key, int column) {
        return ((((base + key) * kKvHeads) + kv_head) * kHeadDim) +
               (column * 8);
      };
      k_next[l] = *reinterpret_cast<const uint4*>(
          keys + at(i / (kHeadDim / 8), i % (kHeadDim / 8)));
      // Neighbouring lanes take neighbouring keys, so the transposed writes
      // below hit different banks.
      v_next[l] =
          *reinterpret_cast<const uint4*>(values + at(i % kTile, i / kTile));
    }
  };
  fetch(0);
  for (std::size_t base = 0; base < padded; base += kTile) {
    __syncthreads();
    for (int l = 0; l < kLoads; ++l) {
      const int i = (l * 256) + tid;
      *reinterpret_cast<uint4*>(
          &k_tile[i / (kHeadDim / 8)][(i % (kHeadDim / 8)) * 8]) = k_next[l];
      const auto* v = reinterpret_cast<const _Float16*>(&v_next[l]);
      for (int j = 0; j < 8; ++j)
        v_tile[((i / kTile) * 8) + j][i % kTile] = v[j];
    }
    __syncthreads();
    if (base + kTile < padded)
      fetch(base + kTile);

    for (int h = 0; h < kTile / 16; ++h) {
      Float8 scores = {};
      for (int c = 0; c < kChunks; ++c)
        scores = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            q[c],
            LoadHalf16(
                &k_tile[(h * 16) + (lane % 16)][(part * kSlice) + (c * 16)]),
            scores);
      for (int i = 0; i < 8; ++i)
        partial[part][(group * 16) + (2 * i) + (lane / 16)]
               [(h * 16) + (lane % 16)] = scores[i];
    }
    __syncthreads();

    // Softmax: four lanes per query, eight keys per lane.
    {
      const int row = tid / 4;
      const int offset = (tid % 4) * 8;
      const float scale = 1.0F / sqrtf(float{kHeadDim});
      // D3 prefix_bidir: a question sees context and itself; the context
      // sees context only. Questions never see another question.
      const int own_segment =
          segments && first + row < tokens ? segments[first + row] : -1;
      float total[8];
      float next = best[row];
      for (int i = 0; i < 8; ++i) {
        const std::size_t key = base + offset + i;
        const bool seen =
            key < tokens && (!segments || segments[key] < 0 ||
                             segments[key] == own_segment);
        total[i] =
            seen ? (partial[0][row][offset + i] + partial[1][row][offset + i]) *
                       scale
                 : -INFINITY;
        next = fmaxf(next, total[i]);
      }
      next = fmaxf(next, __shfl_xor(next, 1, 32));
      next = fmaxf(next, __shfl_xor(next, 2, 32));
      float added = 0.0F;
      for (int i = 0; i < 8; ++i) {
        // The sum uses the rounded weights, as the values do.
        const auto w = static_cast<_Float16>(expf(total[i] - next));
        weights[row][offset + i] = w;
        added += static_cast<float>(w);
      }
      added += __shfl_xor(added, 1, 32);
      added += __shfl_xor(added, 2, 32);
      if (tid % 4 == 0) {
        shrink[row] = expf(best[row] - next);
        sum[row] = (sum[row] * shrink[row]) + added;
      }
      __syncthreads();
      if (tid % 4 == 0)
        best[row] = next;
    }
    Half16 w[kTile / 16];
    for (int h = 0; h < kTile / 16; ++h)
      w[h] = LoadHalf16(&weights[own][h * 16]);
    for (int c = 0; c < kChunks; ++c) {
      for (int i = 0; i < 8; ++i)
        result[c][i] *= shrink[(group * 16) + (2 * i) + (lane / 16)];
      for (int h = 0; h < kTile / 16; ++h)
        result[c] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            w[h],
            LoadHalf16(
                &v_tile[(part * kSlice) + (c * 16) + (lane % 16)][h * 16]),
            result[c]);
    }
  }
  for (int i = 0; i < 8; ++i) {
    const int row = (group * 16) + (2 * i) + (lane / 16);
    if (first + row < tokens)
      for (int c = 0; c < kChunks; ++c)
        out[query_row(row) + (c * 16) + (lane % 16)] = result[c][i] / sum[row];
  }
}

__device__ float Silu(float x) {
  return x / (1.0F + expf(-x));
}

// Each channel mixes a token with the three before it, then SiLU. In the
// isolated layout (starts given), a token's block starts at starts[token]; a
// question's taps before its start read the context's last tokens, as
// Perplexity's fast.py does, and the context's taps stop at token 0.
template<class S>
__global__ void Convolve(const float* in, const float* weight, float* out,
                         std::size_t tokens, const int* starts,
                         std::size_t context) {
  constexpr std::size_t kQkv = QkvOf<S>;
  const std::size_t i = (blockIdx.x * blockDim.x) + threadIdx.x;
  if (i >= tokens * kQkv)
    return;
  const std::size_t token = i / kQkv;
  const std::size_t channel = i % kQkv;
  const std::size_t start =
      starts ? static_cast<std::size_t>(starts[token]) : 0;
  float sum = 0.0F;
  for (std::size_t back = 0; back < kConv; ++back) {
    std::size_t from = token - back;
    if (back > token - start) {
      const std::size_t before = back - (token - start);
      if (start == 0 || before > context)
        break;
      from = context - before;
    }
    sum += in[(from * kQkv) + channel] *
           weight[(channel * kConv) + kConv - 1 - back];
  }
  out[i] = Silu(sum);
}

// Scales every query to length 1/sqrt(kDim) and every key to length 1.
template<class S>
__global__ void UnitVectors(float* qkv) {
  constexpr std::size_t kQkv = QkvOf<S>;
  const std::size_t token = blockIdx.x / (2 * kKeyHeads);
  const std::size_t head = blockIdx.x % (2 * kKeyHeads);
  float* row = qkv + (token * kQkv) + (head * kDim);
  float sum = 0.0F;
  for (std::size_t i = 0; i < kDim; ++i)
    sum += row[i] * row[i];
  __syncthreads();  // every thread reads the whole row before any writes
  const float size = head < kKeyHeads ? 1.0F / sqrtf(float{kDim}) : 1.0F;
  row[threadIdx.x] *= size / sqrtf(sum + kEps);
}

// The gated delta memory. Each head keeps a 128x128 matrix S and walks the
// tokens in order: S *= alpha; S += beta * (v - S k) k'; out = S q.
// DeltaRates first turns alpha and beta into what each token multiplies by.
template<class S>
__global__ void DeltaRates(float* alpha, float* beta, const float* a,
                           const float* dt, std::size_t count) {
  constexpr std::size_t kValueHeads = S::kValueHeads;
  const std::size_t i = (std::size_t{blockIdx.x} * blockDim.x) + threadIdx.x;
  if (i >= count)
    return;
  const std::size_t head = i % kValueHeads;
  alpha[i] = expf(a[head] * log1pf(expf(alpha[i] + dt[head])));
  beta[i] = 1.0F / (1.0F + expf(-beta[i]));
}

// Adds x over the four neighboring lanes that share a row.
__device__ __forceinline__ float AddFour(float x) {
  x += __builtin_bit_cast(
      float, __builtin_amdgcn_update_dpp(0, __builtin_bit_cast(int, x), 0x161,
                                         0xF, 0xF, false));
  x += __builtin_bit_cast(
      float, __builtin_amdgcn_update_dpp(0, __builtin_bit_cast(int, x), 0x162,
                                         0xF, 0xF, false));
  return x;
}

// One block per head. Four lanes share a row of memory, each holding 32 of its
// 128 numbers in registers, for two rows at once (gufo's row split).
// With spans, block row y walks spans[2y + 1] tokens from spans[2y]; without,
// all tokens. The memory starts from `init` (FP32, [head][row][column]) or
// zeros, and is written to `save` at the end when given.
template<class S>
__launch_bounds__(256) __global__
    void DeltaMemory(const float* __restrict__ qkv,
                     const float* __restrict__ decays,
                     const float* __restrict__ rates, float* __restrict__ out,
                     int tokens, const int* __restrict__ spans,
                     const float* __restrict__ init, float* __restrict__ save) {
  constexpr std::size_t kQkv = QkvOf<S>;
  constexpr std::size_t kValueHeads = S::kValueHeads;
  constexpr std::size_t kInner = InnerOf<S>;
  const int head = static_cast<int>(blockIdx.x);
  const int wave = static_cast<int>(threadIdx.x) >> 5;
  const int lane = static_cast<int>(threadIdx.x) & 31;
  const int part = (lane & 3) * 8;
  const int row = (wave * 16) + (lane >> 2);
  std::size_t first = 0;
  if (spans) {
    first = static_cast<std::size_t>(spans[2 * blockIdx.y]);
    tokens = spans[(2 * blockIdx.y) + 1];
  }
  const float* q_at = qkv + (first * kQkv) + ((head % kKeyHeads) * kDim);
  const float* k_at = q_at + (kKeyHeads * kDim);
  const float* v_at =
      qkv + (first * kQkv) + (2 * kKeyHeads * kDim) + (head * kDim);
  const float* decay_at = decays + (first * kValueHeads) + head;
  const float* rate_at = rates + (first * kValueHeads) + head;
  float* out_at = out + (first * kInner) + (head * kDim);
  const auto stored = [&](int r) {
    return ((((head * kDim) + row + (r * 8)) * kDim) / 4) + part;
  };
  float4 memory[2][8];
#pragma unroll
  for (int r = 0; r < 2; ++r)
#pragma unroll
    for (int i = 0; i < 8; ++i)
      memory[r][i] = init ? reinterpret_cast<const float4*>(init)[stored(r) + i]
                          : make_float4(0.0F, 0.0F, 0.0F, 0.0F);
  for (int t = 0; t < tokens; ++t) {
    float4 q[8];
    float4 k[8];
#pragma unroll
    for (int i = 0; i < 8; ++i) {
      q[i] = reinterpret_cast<const float4*>(q_at)[part + i];
      k[i] = reinterpret_cast<const float4*>(k_at)[part + i];
    }
    const float decay = *decay_at;
    const float rate = *rate_at;
#pragma unroll
    for (int r = 0; r < 2; ++r) {
      float found = 0.0F;
#pragma unroll
      for (int i = 0; i < 8; ++i) {
        const float4 m = memory[r][i];
        found +=
            (m.x * k[i].x) + (m.y * k[i].y) + (m.z * k[i].z) + (m.w * k[i].w);
      }
      found = AddFour(found);
      const float change = (v_at[row + (r * 8)] - (decay * found)) * rate;
      float sum = 0.0F;
#pragma unroll
      for (int i = 0; i < 8; ++i) {
        float4 m = memory[r][i];
        m.x = (m.x * decay) + (change * k[i].x);
        m.y = (m.y * decay) + (change * k[i].y);
        m.z = (m.z * decay) + (change * k[i].z);
        m.w = (m.w * decay) + (change * k[i].w);
        memory[r][i] = m;
        sum +=
            (m.x * q[i].x) + (m.y * q[i].y) + (m.z * q[i].z) + (m.w * q[i].w);
      }
      sum = AddFour(sum);
      if (part == 0)
        out_at[row + (r * 8)] = sum;
    }
    q_at += kQkv;
    k_at += kQkv;
    v_at += kQkv;
    decay_at += kValueHeads;
    rate_at += kValueHeads;
    out_at += kInner;
  }
  if (save)
#pragma unroll
    for (int r = 0; r < 2; ++r)
#pragma unroll
      for (int i = 0; i < 8; ++i)
        reinterpret_cast<float4*>(save)[stored(r) + i] = memory[r][i];
}

unsigned Blocks(std::size_t items, std::size_t size) {
  return static_cast<unsigned>((items + size - 1) / size);
}

struct Weight {
  gufo::core::GgmlType type{};
  void* data = nullptr;
  const float* floats() const { return static_cast<const float*>(data); }
};

struct Layer {
  Weight attn_norm, ffn_norm, ffn_gate, ffn_up, ffn_down;
  Weight q, k, v, output, q_norm, k_norm;                 // attention
  Weight qkv, gate, alpha, beta, a, dt, conv, norm, out;  // recurrent
};

float FromBf16(std::uint16_t x) {
  return __bfloat162float(std::bit_cast<__hip_bfloat16>(x));
}

// Rounds to the nearest BF16, ties to even.
std::uint16_t ToBf16(float x) {
  return std::bit_cast<std::uint16_t>(__float2bfloat16(x));
}

}  // namespace

struct Engine::Impl {
  // Weights: uploaded once by the constructor; Reserve never touches them.
  // The source is a converted GGUF (OpenGgufSource) or the official part
  // directory (OpenPartSource), which derives tensors at load.
  std::shared_ptr<const WeightSource> source;
  std::vector<std::uint8_t> staging;  // one derived tensor at a time
  std::vector<void*> owned;  // weight allocations
  std::uint64_t resident_bytes = 0;
  std::unique_ptr<gufo::hip::WeightUpload> upload;
  Weight embedding;
  Sizes s{};
  std::vector<Layer> layers;
  const float* output_norm = nullptr;
  const float* readout = nullptr;

  // Workspace: one pass's activation buffers, all carved from one block by
  // Reserve at the offsets of Engine::Layout. Nothing below is a weight.
  std::size_t maximum = 0;   // tokens a pass may hold; 0 before Reserve
  std::size_t capacity = 0;  // maximum rounded up to whole tiles
  std::size_t ffn_rows = 0;  // rows of ffn_gate and ffn_up
  // The block Reserve(rows) takes from when no allocator is given: plain
  // hipMalloc (at least 256-byte aligned, all the layout needs), grown when
  // too small, never shrunk.
  struct OwnedBlock final : reax::PassAllocator {
    void* block = nullptr;
    std::size_t bytes = 0;
    void* Take(std::size_t want) override {
      if (bytes < want) {
        Release();
        HIP_CHECK(hipMalloc(&block, want));
        bytes = want;
      }
      return block;
    }
    void Release() {
      if (block)
        HIP_CHECK(hipFree(block));
      block = nullptr;
      bytes = 0;
    }
    ~OwnedBlock() override {
      if (block)
        gufo::hip::LogCleanupError(hipFree(block));
    }
  } own;
  std::uint32_t* ids = nullptr;
  float *x = nullptr, *y = nullptr, *q = nullptr, *k = nullptr, *v = nullptr,
        *gate_values = nullptr, *wide = nullptr, *mixed = nullptr,
        *alpha = nullptr, *beta = nullptr;
  _Float16* packed = nullptr;  // keys, then values
  float* ffn_gate = nullptr;
  _Float16* ffn_up = nullptr;  // already gated, so 16-bit
  // The next multiply's input: 16-bit for MultiplyHalf, 8-bit for MultiplyQ8.
  void* input = nullptr;
  // The isolated layout, set per pass. Off: one block, plain positions.
  bool isolated = false;
  std::size_t context = 0;  // tokens before the first question
  std::size_t questions = 0;
  int* segments = nullptr;  // per token: -1 in the context, else question
  int* starts = nullptr;    // per token: where its block starts
  int* spans = nullptr;     // context, then each question: start, length
  float* memory = nullptr;  // recurrent memory at the context's end
  std::int32_t* positions = nullptr;  // per token: T, H, W
  gufo::models::qwen::vision::DeviceRope* rope = nullptr;

  ~Impl() {
    upload.reset();
    for (void* p : owned)
      gufo::hip::LogCleanupError(hipFree(p));
  }

  // Device memory for a weight, owned for the engine's lifetime.
  void* Allocate(std::size_t bytes) {
    void* p = nullptr;
    HIP_CHECK(hipMalloc(&p, bytes));
    owned.push_back(p);
    resident_bytes += bytes;
    return p;
  }

  // Points every workspace buffer into block, laid out for up to rows tokens.
  void Carve(void* block, std::size_t rows) {
    const PassLayout at = Engine::Layout(rows);
    // Gufo sizes the 8-bit input itself; the layout's 16-bit size covers it.
    if (gufo::hip::QuantizedActivationBytes(at.rows, s.inner) >
        at.rows * s.attention * sizeof(_Float16))
      throw std::logic_error("D3 pass layout: 8-bit input does not fit");
    auto* base = static_cast<std::uint8_t*>(block);
    const auto f32 = [&](std::size_t offset) {
      return reinterpret_cast<float*>(base + offset);
    };
    ids = reinterpret_cast<std::uint32_t*>(base + at.ids);
    x = f32(at.x);
    y = f32(at.y);
    q = f32(at.q);
    k = f32(at.k);
    v = f32(at.v);
    gate_values = f32(at.gate_values);
    wide = f32(at.wide);
    mixed = f32(at.mixed);
    alpha = f32(at.alpha);
    beta = f32(at.beta);
    packed = reinterpret_cast<_Float16*>(base + at.packed);
    ffn_gate = f32(at.ffn_gate);
    ffn_up = reinterpret_cast<_Float16*>(base + at.ffn_up);
    input = base + at.input;
    segments = reinterpret_cast<int*>(base + at.segments);
    starts = reinterpret_cast<int*>(base + at.starts);
    spans = reinterpret_cast<int*>(base + at.spans);
    memory = f32(at.memory);
    positions = reinterpret_cast<std::int32_t*>(base + at.positions);
    rope = reinterpret_cast<gufo::models::qwen::vision::DeviceRope*>(
        base + at.rope);
    maximum = rows;
    capacity = at.rows;
    ffn_rows = at.ffn_rows;
  }
  void Unreserve() {
    maximum = capacity = ffn_rows = 0;
  }
  // Every Reserve: one Take of exactly PassBytes(rows), after the device has
  // finished whatever another member queued on that memory.
  void Reserve(std::size_t rows, reax::PassAllocator& allocator);
  void LoadModel(std::shared_ptr<const WeightSource> from);

  const SourceTensor& Find(const std::string& name, std::size_t elements) {
    const auto* info = source->Find(name);
    if (!info || info->ElementCount() != elements)
      throw std::runtime_error("missing or misshapen tensor: " + name);
    return *info;
  }
  // What a tensor is used for decides which formats it may be stored in.
  enum class Use { kMultiply, kFloats, kTable };
  Weight Load(const std::string& name, std::size_t elements,
              Use use = Use::kMultiply) {
    const auto& info = Find(name, elements);
    if (use == Use::kFloats && info.type != gufo::core::GgmlType::kF32)
      throw std::runtime_error("not float32: " + name);
    // Checked here so an unsupported file fails at load, not mid-question.
    if (use == Use::kMultiply && !HalfReads(info.type))
      throw std::runtime_error(
          name + " is stored as " +
          std::string(gufo::core::ToString(info.type)) +
          "; this extension reads Q4_K, Q5_K, Q6_K, Q8_0 and BF16 weights");
    Weight w{info.type, Allocate(info.size_bytes)};
    std::string error;
    if (info.mapped) {
      if (!upload->CopyMapped(info.mapped, info.size_bytes, w.data, &error))
        throw std::runtime_error(error);
    } else {
      // Derived at load (release route): one tensor of host memory at a time.
      staging.resize(info.size_bytes);
      source->Materialize(info, staging);
      HIP_CHECK(hipMemcpy(w.data, staging.data(), info.size_bytes,
                          hipMemcpyHostToDevice));
    }
    return w;
  }

  void LoadLayer(std::size_t i) {
    Layer& l = layers[i];
    const std::string at = "blk." + std::to_string(i) + ".";
    LoadWeights(l, i, at);

  }
  void LoadWeights(Layer& l, std::size_t i, const std::string& at) {
    l.attn_norm = Load(at + "attn_norm.weight", s.hidden, Use::kFloats);
    l.ffn_norm =
        Load(at + "post_attention_norm.weight", s.hidden, Use::kFloats);
    l.ffn_gate = Load(at + "ffn_gate.weight", s.hidden * s.ffn);
    l.ffn_up = Load(at + "ffn_up.weight", s.hidden * s.ffn);
    l.ffn_down = Load(at + "ffn_down.weight", s.hidden * s.ffn);
    if (i % 4 == 3) {
      constexpr std::size_t kKv = kKvHeads * kHeadDim;
      l.q = Load(at + "attn_q.weight", s.hidden * 2 * s.attention);
      l.k = Load(at + "attn_k.weight", s.hidden * kKv);
      l.v = Load(at + "attn_v.weight", s.hidden * kKv);
      l.output = Load(at + "attn_output.weight", s.attention * s.hidden);
      l.q_norm = Load(at + "attn_q_norm.weight", kHeadDim, Use::kFloats);
      l.k_norm = Load(at + "attn_k_norm.weight", kHeadDim, Use::kFloats);
      return;
    }
    l.qkv = Load(at + "attn_qkv.weight", s.hidden * s.qkv);
    l.gate = Load(at + "attn_gate.weight", s.hidden * s.inner);
    l.alpha = Load(at + "ssm_alpha.weight", s.hidden * s.value_heads);
    l.beta = Load(at + "ssm_beta.weight", s.hidden * s.value_heads);
    l.a = Load(at + "ssm_a", s.value_heads, Use::kFloats);
    l.dt = Load(at + "ssm_dt.bias", s.value_heads, Use::kFloats);
    l.conv = Load(at + "ssm_conv1d.weight", s.qkv * kConv, Use::kFloats);
    l.norm = Load(at + "ssm_norm.weight", kDim, Use::kFloats);
    l.out = Load(at + "ssm_out.weight", s.inner * s.hidden);
  }

  void MultiplyHalf(const Weight& w, float* out, std::size_t n, std::size_t to,
                    std::size_t from) {
    HalfMultiply(w.type, w.data, input, out, n, to, from);
  }
  void Multiply(const Weight& w, const void* in, float* out, std::size_t n,
                std::size_t to, std::size_t from) {
    HalfMultiply(w.type, w.data, in, out, n, to, from);
  }
  // out = w times input, which is 8-bit (Q8_1).
  void MultiplyQ8(const Weight& w, float* out, std::size_t n, std::size_t to,
                  std::size_t from) {
    gufo::hip::LaunchBatchedQuantGEMMPreQuantized(w.type, w.data, input, out, n,
                                                  to, from);
  }

  // Every token looks at every token, before and after it.
  template<class S>
  void Attention(const Layer& l, std::size_t n) {
    constexpr std::size_t kHidden = S::kHidden, kHeads = S::kHeads,
                          kAttention = AttentionOf<S>;
    constexpr std::size_t kKv = kKvHeads * kHeadDim;
    MultiplyHalf(l.q, wide, n, 2 * kAttention, kHidden);
    MultiplyHalf(l.k, k, n, kKv, kHidden);
    MultiplyHalf(l.v, v, n, kKv, kHidden);
    gufo::hip::LaunchBatchedUnpackQG(wide, q, gate_values, n, kHeads, kHeadDim);
    HeadNorm<<<n * kHeads, kHeadDim>>>(q, l.q_norm.floats());
    HeadNorm<<<n * kKvHeads, kHeadDim>>>(k, l.k_norm.floats());
    gufo::hip::LaunchBatchedRoPE(q, k, n, kHeads, kKvHeads, kHeadDim, kRotary,
                                 0, kRopeTheta, nullptr,
                                 isolated ? rope : nullptr);
    const std::size_t padded = (n + 31) / 32 * 32;
    _Float16* values = packed + (padded * kKv);
    PackKeysValues<<<Blocks(padded * kKv, 256), 256>>>(k, v, packed, values, n,
                                                       padded);
    AttentionKernel<S><<<dim3(Blocks(n, 64), kHeads), 256>>>(
        q, packed, values, mixed, n, padded, isolated ? segments : nullptr);
    HalfGate(mixed, gate_values, input, n * kAttention);
    MultiplyHalf(l.output, y, n, kHidden, kAttention);
  }

  // Every token sees itself and the tokens before it.
  template<class S>
  void Recurrent(const Layer& l, std::size_t n) {
    constexpr std::size_t kHidden = S::kHidden, kValueHeads = S::kValueHeads,
                          kInner = InnerOf<S>, kQkv = QkvOf<S>;
    MultiplyHalf(l.qkv, wide, n, kQkv, kHidden);
    MultiplyHalf(l.gate, gate_values, n, kInner, kHidden);
    MultiplyHalf(l.alpha, alpha, n, kValueHeads, kHidden);
    MultiplyHalf(l.beta, beta, n, kValueHeads, kHidden);
    Convolve<S><<<Blocks(n * kQkv, 256), 256>>>(
        wide, l.conv.floats(), mixed, n, isolated ? starts : nullptr, context);
    UnitVectors<S><<<n * 2 * kKeyHeads, kDim>>>(mixed);
    DeltaRates<S><<<Blocks(n * kValueHeads, 256), 256>>>(
        alpha, beta, l.a.floats(), l.dt.floats(), n * kValueHeads);
    if (isolated) {
      // The context from an empty memory, then every question from the
      // context's memory, kept in FP32.
      DeltaMemory<S><<<dim3(kValueHeads, 1), 256>>>(mixed, alpha, beta, q, 0,
                                                    spans, nullptr, memory);
      DeltaMemory<S><<<dim3(kValueHeads, questions), 256>>>(
          mixed, alpha, beta, q, 0, spans + 2, memory, nullptr);
    } else {
      DeltaMemory<S><<<kValueHeads, 256>>>(mixed, alpha, beta, q,
                                           static_cast<int>(n), nullptr,
                                           nullptr, nullptr);
    }
    // Gufo's 8-bit multiply can't read BF16, so full precision stays 16-bit.
    // The adapter needs a 16-bit input too.
    if (l.out.type == gufo::core::GgmlType::kBF16) {
      HalfNormGate(q, l.norm.floats(), gate_values, input, n, kValueHeads,
                   kDim);
      MultiplyHalf(l.out, y, n, kHidden, kInner);
      return;
    }
    gufo::hip::LaunchBatchedFusedSSMPostNormGateQuantizeQ8_1(
        q, l.norm.floats(), gate_values, input, n, kInner, kValueHeads, kDim);
    MultiplyQ8(l.out, y, n, kHidden, kInner);
  }

  // At most ffn_rows tokens at a time: one piece up to the ordinary pack cap.
  // Chunks start on whole 256-row tiles, so every token keeps its place in
  // its GEMM tile and gets the same bits as in one piece.
  template<class S>
  void Feedforward(const Layer& l, std::size_t n) {
    constexpr std::size_t kHidden = S::kHidden, kFfn = S::kFfn;
    for (std::size_t first = 0; first < n; first += ffn_rows) {
      const std::size_t rows = std::min(ffn_rows, n - first);
      const auto* in = static_cast<const _Float16*>(input) + (first * kHidden);
      Multiply(l.ffn_gate, in, ffn_gate, rows, kFfn, kHidden);
      HalfMultiply(l.ffn_up.type, l.ffn_up.data, in, ffn_up, rows, kFfn,
                   kHidden, ffn_gate);
      Multiply(l.ffn_down, ffn_up, y + (first * kHidden), rows, kHidden, kFfn);
    }
  }

  // Sets the isolated layout for a pass: ends holds the context's end, then
  // each question's end. Fewer than two ends turns it off.
  void Isolate(std::span<const std::uint32_t> ends, std::size_t n) {
    isolated = ends.size() >= 2;
    if (!isolated)
      return;
    if (ends.back() != n || ends[0] == 0)
      throw std::invalid_argument("question ends do not match the prompt");
    for (std::size_t i = 1; i < ends.size(); ++i)
      if (ends[i] <= ends[i - 1])
        throw std::invalid_argument("a question is empty");
    context = ends[0];
    questions = ends.size() - 1;
    std::vector<int> segment(n, -1), start(n, 0);
    std::vector<int> span{0, static_cast<int>(context)};
    std::vector<std::int32_t> position(n * 3);
    for (std::size_t t = 0; t < context; ++t) {
      const std::array<std::int32_t, 3> p{static_cast<int>(t),
                                        static_cast<int>(t),
                                        static_cast<int>(t)};
      std::copy(p.begin(), p.end(), position.begin() + (t * 3));
    }
    // Every question is numbered as if it came right after the context.
    for (std::size_t qi = 0; qi < questions; ++qi) {
      span.push_back(static_cast<int>(ends[qi]));
      span.push_back(static_cast<int>(ends[qi + 1] - ends[qi]));
      for (std::size_t t = ends[qi]; t < ends[qi + 1]; ++t) {
        segment[t] = static_cast<int>(qi);
        start[t] = static_cast<int>(ends[qi]);
        for (std::size_t axis = 0; axis < 3; ++axis)
          position[(t * 3) + axis] = position[((context - 1) * 3) + axis] + 1 +
                                     static_cast<std::int32_t>(t - ends[qi]);
      }
    }
    HIP_CHECK(hipMemcpy(segments, segment.data(), n * sizeof(int),
                        hipMemcpyHostToDevice));
    HIP_CHECK(hipMemcpy(starts, start.data(), n * sizeof(int),
                        hipMemcpyHostToDevice));
    HIP_CHECK(hipMemcpy(spans, span.data(), span.size() * sizeof(int),
                        hipMemcpyHostToDevice));
    HIP_CHECK(hipMemcpy(positions, position.data(),
                        position.size() * sizeof(std::int32_t),
                        hipMemcpyHostToDevice));
    const gufo::models::qwen::vision::DeviceRope table{
        positions, static_cast<std::uint32_t>(n), 0};
    HIP_CHECK(hipMemcpy(rope, &table, sizeof(table), hipMemcpyHostToDevice));
  }

  // Runs every layer; the last hidden state is then x + y.
  void Forward(std::span<const std::uint32_t> prompt,
               std::span<const std::uint32_t> ends,
               std::vector<LayerTrace>* trace = nullptr) {
    ForwardAs<Shape27B>(prompt, ends, trace);
  }
  template<class S>
  void ForwardAs(std::span<const std::uint32_t> prompt,
                 std::span<const std::uint32_t> ends,
                 std::vector<LayerTrace>* trace) {
    constexpr std::size_t kLayers = S::kLayers, kHidden = S::kHidden;
    const std::size_t n = prompt.size();
    if (n == 0)
      throw std::invalid_argument("the prompt does not fit");
    // The caller sizes the workspace for its largest pass, so this is a
    // sizing error, not an input the member could refuse.
    if (maximum == 0)
      throw std::runtime_error("D3 pass memory is not reserved");
    if (n > maximum)
      throw std::runtime_error("a D3 pass of " + std::to_string(n) +
                               " tokens exceeds the reserved " +
                               std::to_string(maximum));
    if (std::ranges::any_of(prompt, [](std::uint32_t token) { return token >= 248320; }))
      throw std::invalid_argument("a D3 token is outside the vocabulary");
    Isolate(ends, n);
    HIP_CHECK(hipMemcpy(ids, prompt.data(), n * 4, hipMemcpyHostToDevice));
    gufo::hip::LaunchBatchedEmbeddingLookup(embedding.data, embedding.type, ids,
                                            x, n, kHidden);
    const float* add = nullptr;  // the layer before's result, not yet in x
    for (std::size_t i = 0; i < kLayers; ++i) {
      const Layer& l = layers[i];
      HalfAddNorm(x, add, l.attn_norm.floats(), input, n, kHidden, kEps);
      i % 4 == 3 ? Attention<S>(l, n) : Recurrent<S>(l, n);
      HalfAddNorm(x, y, l.ffn_norm.floats(), input, n, kHidden, kEps);
      Feedforward<S>(l, n);
      add = y;
      if (trace) {
        LayerTrace stage{i, {}};
        std::vector<float> residual(kHidden), delta(kHidden);
        for (const auto end : ends.subspan(1)) {
          const auto offset = std::size_t{end - 1} * kHidden;
          HIP_CHECK(hipMemcpy(residual.data(), x + offset, kHidden * sizeof(float),
                              hipMemcpyDeviceToHost));
          HIP_CHECK(hipMemcpy(delta.data(), y + offset, kHidden * sizeof(float),
                              hipMemcpyDeviceToHost));
          for (std::size_t column = 0; column < kHidden; ++column)
            stage.question_residuals.push_back(residual[column] + delta[column]);
        }
        trace->push_back(std::move(stage));
      }
    }
    isolated = false;
    // A kernel that failed to start leaves old numbers behind: stop here.
    HIP_CHECK(hipGetLastError());
  }

  // Row r of the last hidden state after the final norm, on the CPU.
  std::vector<float> Normed(std::size_t r) const {
    const std::size_t hidden = s.hidden;
    std::vector<float> row(hidden);
    std::vector<float> rest(hidden);
    const std::size_t at = r * hidden;
    HIP_CHECK(hipMemcpy(row.data(), x + at, hidden * 4, hipMemcpyDeviceToHost));
    HIP_CHECK(
        hipMemcpy(rest.data(), y + at, hidden * 4, hipMemcpyDeviceToHost));
    double sum = 0.0;
    for (std::size_t i = 0; i < hidden; ++i) {
      row[i] += rest[i];
      sum += double{row[i]} * row[i];
    }
    const float scale =
        1.0F / std::sqrt(static_cast<float>(sum / hidden) + kEps);
    for (std::size_t i = 0; i < hidden; ++i)
      row[i] = FromBf16(ToBf16(row[i] * scale * output_norm[i]));
    return row;
  }

  // D3's trained 255-row FP32 readout, with no vocabulary-table substitute.
  std::vector<float> ScoresAt(std::size_t r) const {
    const std::size_t hidden = s.hidden;
    const auto row = Normed(r);
    std::vector<float> out(255);
    for (std::size_t code = 0; code < out.size(); ++code) {
      const float* w = readout + code * hidden;
      float score = 0.0F;
      for (std::size_t i = 0; i < hidden; ++i) score += row[i] * w[i];
      out[code] = score;
    }
    return out;
  }

};

namespace {
std::size_t CheckedTokens(std::size_t tokens) {
  if (tokens == 0 || tokens > Engine::kMaximumTokens)
    throw std::invalid_argument("D3 engine capacity must be 1..100000 tokens");
  return tokens;
}
}  // namespace

// Uploads every weight once. Allocates no activation memory.
void Engine::Impl::LoadModel(std::shared_ptr<const WeightSource> from) {
  Impl& m = *this;
  if (!from)
    throw std::invalid_argument("D3 engine needs a weight source");
  // OpenGgufSource ran ValidateArtifact and the qwen35.* geometry checks;
  // OpenPartSource checked config.json, decision_config.json and every
  // tensor's name, dtype and shape.
  m.source = std::move(from);
  m.s = SizesOf<Shape27B>();
  m.layers.resize(m.s.layers);
  std::string error;
  m.upload = gufo::hip::WeightUpload::Create(m.source->Regions(), &error);
  if (!m.upload)
    throw std::runtime_error(error);
  const auto& readout = m.Find("reax.readout.weight", 255 * m.s.hidden);
  if (readout.type != gufo::core::GgmlType::kF32 ||
      readout.dimensions != std::vector<std::uint64_t>{m.s.hidden, 255})
    throw std::runtime_error("reax.readout.weight must be FP32 [255,5120]");
  m.readout = m.source->Readout().data();
  if (m.Find("output_norm.weight", m.s.hidden).type != gufo::core::GgmlType::kF32)
    throw std::runtime_error("output_norm.weight must be FP32");
  m.output_norm = m.source->OutputNorm().data();
  const auto* embedding = m.source->Find("token_embd.weight");
  if (!embedding || embedding->type != gufo::core::GgmlType::kBF16 ||
      embedding->dimensions != std::vector<std::uint64_t>{m.s.hidden, 248320})
    throw std::runtime_error("token_embd.weight must be BF16 [248320,5120]");
  m.embedding = m.Load("token_embd.weight", embedding->ElementCount(), Impl::Use::kTable);
  for (std::size_t i = 0; i < m.s.layers; ++i)
    m.LoadLayer(i);
  if (!m.upload->Finish(&error))
    throw std::runtime_error(error);
  // Every copy has landed. Its 16 pinned staging buffers and reader threads
  // would otherwise stay with the resident weights for the engine's life.
  m.upload.reset();
  std::vector<std::uint8_t>().swap(m.staging);
}

Engine::Engine(std::shared_ptr<const WeightSource> source)
    : impl_(std::make_unique<Impl>()) {
  impl_->LoadModel(std::move(source));
}

Engine::Engine(std::shared_ptr<const WeightSource> source, std::size_t max_tokens)
    : impl_(std::make_unique<Impl>()) {
  CheckedTokens(max_tokens);  // before the weights, as a refusal is cheap
  impl_->LoadModel(std::move(source));
  Reserve(max_tokens);
}

Engine::Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
               ArtifactPrecision precision)
    : Engine(std::shared_ptr<const WeightSource>(
          OpenGgufSource(std::move(reader), precision))) {}

Engine::Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
               std::size_t max_tokens, ArtifactPrecision precision)
    : impl_(std::make_unique<Impl>()) {
  CheckedTokens(max_tokens);  // before the weights, as a refusal is cheap
  impl_->LoadModel(OpenGgufSource(std::move(reader), precision));
  Reserve(max_tokens);
}

void Engine::Impl::Reserve(std::size_t rows, reax::PassAllocator& allocator) {
  const std::size_t bytes = PassBytes(CheckedTokens(rows));
  Unreserve();
  HIP_CHECK(hipDeviceSynchronize());
  void* block = allocator.Take(bytes);
  if (!block)
    throw std::runtime_error("the pass allocator returned no D3 workspace");
  Carve(block, rows);
}

void Engine::Reserve(std::size_t rows, reax::PassAllocator& allocator) {
  if (impl_->own.block) {  // the workspace now lives in the caller's memory
    impl_->Unreserve();
    HIP_CHECK(hipDeviceSynchronize());
    impl_->own.Release();
  }
  impl_->Reserve(rows, allocator);
}

void Engine::Reserve(std::size_t rows) {
  impl_->Reserve(rows, impl_->own);
}

std::size_t Engine::Capacity() const {
  return impl_->maximum;
}

std::uint64_t Engine::ResidentBytes() const {
  return impl_->resident_bytes;
}

Engine::~Engine() = default;

std::vector<std::vector<float>> Engine::Scores(
    std::span<const std::uint32_t> prompt, std::span<const std::uint32_t> ends) {
  if (ends.size() < 2) throw std::invalid_argument("D3 needs state and question boundaries");
  impl_->Forward(prompt, ends);
  std::vector<std::vector<float>> out;
  for (const std::uint32_t end : ends.subspan(1)) out.push_back(impl_->ScoresAt(end - 1));
  return out;
}
std::vector<std::vector<float>> Engine::TraceScores(
    std::span<const std::uint32_t> prompt, std::span<const std::uint32_t> ends,
    std::vector<LayerTrace>& trace, std::vector<std::vector<float>>* final_hidden) {
  if (ends.size() < 2) throw std::invalid_argument("D3 needs state and question boundaries");
  trace.clear();
  if (final_hidden) final_hidden->clear();
  impl_->Forward(prompt, ends, &trace);
  std::vector<std::vector<float>> out;
  for (const std::uint32_t end : ends.subspan(1)) {
    out.push_back(impl_->ScoresAt(end - 1));
    if (final_hidden) final_hidden->push_back(impl_->Normed(end - 1));
  }
  return out;
}
}  // namespace reax::d3
