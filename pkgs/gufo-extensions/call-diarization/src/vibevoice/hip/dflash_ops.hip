// Dynamic convolution/selector graph adapted from vibevoice.c dflash2,
// revision998aafe6cfb4b6960ef1ae66af347eae54d946d4, MIT.
// Copyright(c)2026 Nikita Davidchuk and vibevoice.c contributors.
// BF16 proposals are independent of exact full-vocabulary target verification.
#include <cmath>

#include "dflash_ops.hpp"

namespace gufo::models::vibevoice::hip {
namespace {
constexpr std::size_t H = 3584, B = 8, V = 32768, R = 256, K = 16;
__global__ void Tap(const float* h, hip_bfloat16* taps, std::size_t rows,
                    std::size_t slot) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < rows * H)
    taps[(i / H * 5 + slot) * H + i % H] = hip_bfloat16(h[i]);
}
__global__ void Norm(const float* x, const float* weight,
                     hip_bfloat16* output) {
  const auto row = blockIdx.x, t = threadIdx.x;
  float sum = 0;
  for (std::size_t i = t; i < H; i += blockDim.x)
    sum += x[row * H + i] * x[row * H + i];
  __shared__ float ss[256];
  ss[t] = sum;
  __syncthreads();
  for (unsigned int step = 128; step; step /= 2) {
    if (t < step)
      ss[t] += ss[t + step];
    __syncthreads();
  }
  const float inverse = rsqrtf(ss[0] / float(H) + 1e-6F);
  for (std::size_t i = t; i < H; i += blockDim.x)
    output[row * H + i] =
        hip_bfloat16(float(hip_bfloat16(x[row * H + i] * inverse)) * weight[i]);
}
__global__ void Conv(const hip_bfloat16* x, const float* dynamic,
                     const hip_bfloat16* base, hip_bfloat16* out, bool post) {
  const auto c = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  const auto row = std::size_t(blockIdx.y);
  if (c >= H)
    return;
  constexpr std::size_t groups = H / 16, stride = 4 * groups;
  float sum = 0;
  for (std::size_t offset = 0; offset < 2 && offset <= row; ++offset) {
    const auto value = float(x[(row - offset) * H + c]);
    sum += float(base[(std::size_t(post) * 2 + offset) * H + c]) * value;
    sum += float(hip_bfloat16(
               dynamic[row * stride + std::size_t(post) * 2 * groups +
                       offset * groups + c / 16])) *
           value;
  }
  out[row * H + c] = hip_bfloat16(sum);
}
__global__ void Residual(float* hidden, const hip_bfloat16* update) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < B * H)
    hidden[i] += float(update[i]);
}
// Draft rows see the whole draft block plus committed context. This is not a
// causal target-attention kernel; it can never be selected for verification.
__global__ void Attention(const float* q, const float* key, const float* value,
                          hip_bfloat16* out, std::size_t layer,
                          std::size_t sequence, std::size_t capacity,
                          float* all_scores) {
  const auto head = std::size_t(blockIdx.x), row = std::size_t(blockIdx.y),
             t = std::size_t(threadIdx.x), kv = head / 7;
  auto* scores = all_scores + (row * 28 + head) * sequence;
  const auto base = ((layer * 4 + kv) * capacity) * 128;
  __shared__ float reduction[256];
  float maximum = -INFINITY;
  for (std::size_t pos = t; pos < sequence; pos += blockDim.x) {
    float sum = 0;
    for (std::size_t d = 0; d < 128; ++d)
      sum += q[(row * 28 + head) * 128 + d] * key[base + pos * 128 + d];
    scores[pos] = sum * 0.08838834764831844F;
    maximum = fmaxf(maximum, scores[pos]);
  }
  reduction[t] = maximum;
  __syncthreads();
  for (std::size_t step = 128; step; step /= 2) {
    if (t < step)
      reduction[t] = fmaxf(reduction[t], reduction[t + step]);
    __syncthreads();
  }
  maximum = reduction[0];
  __syncthreads();
  float sum = 0;
  for (std::size_t pos = t; pos < sequence; pos += blockDim.x) {
    const float e = expf(scores[pos] - maximum);
    scores[pos] = e;
    sum += e;
  }
  reduction[t] = sum;
  __syncthreads();
  for (std::size_t step = 128; step; step /= 2) {
    if (t < step)
      reduction[t] += reduction[t + step];
    __syncthreads();
  }
  const float inverse = 1.F / reduction[0];
  __syncthreads();
  for (std::size_t pos = t; pos < sequence; pos += blockDim.x)
    scores[pos] *= inverse;
  __syncthreads();
  if (t < 128) {
    float result = 0;
    for (std::size_t pos = 0; pos < sequence; ++pos)
      result += scores[pos] * value[base + pos * 128 + t];
    out[(row * 28 + head) * 128 + t] = hip_bfloat16(result);
  }
}
__global__ void Gather(const hip_bfloat16* target, const std::uint32_t* vocab,
                       hip_bfloat16* output) {
  const auto row = std::size_t(blockIdx.y),
             c = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (c < H)
    output[row * H + c] = target[std::size_t(vocab[row]) * H + c];
}
__global__ void TopK(const float* logits, const std::uint32_t* vocabulary,
                     float* unary, std::uint32_t* candidates) {
  const auto row = std::size_t(blockIdx.x), t = std::size_t(threadIdx.x);
  __shared__ float best_value[256];
  __shared__ std::uint32_t best_id[256], used[K];
  for (std::size_t rank = 0; rank < K; ++rank) {
    float best = -INFINITY;
    std::uint32_t id = UINT32_MAX;
    for (std::uint32_t c = t; c < V; c += blockDim.x) {
      bool eligible = true;
      for (std::size_t j = 0; j < rank; ++j)
        eligible &= used[j] != c;
      const auto score = logits[row * V + c];
      if (eligible && isfinite(score) &&
          (score > best || (score == best && c < id))) {
        best = score;
        id = c;
      }
    }
    best_value[t] = best;
    best_id[t] = id;
    __syncthreads();
    for (std::size_t step = 128; step; step /= 2) {
      if (t < step && (best_value[t + step] > best_value[t] ||
                       (best_value[t + step] == best_value[t] &&
                        best_id[t + step] < best_id[t]))) {
        best_value[t] = best_value[t + step];
        best_id[t] = best_id[t + step];
      }
      __syncthreads();
    }
    if (!t) {
      used[rank] = best_id[0];
      unary[row * K + rank] = best_value[0];
      candidates[row * K + rank] =
          best_id[0] < V ? vocabulary[best_id[0]] : UINT32_MAX;
    }
    __syncthreads();
  }
}
__global__ void Walk(const float* hidden_projection, const hip_bfloat16* pred,
                     const hip_bfloat16* succ, std::uint32_t anchor,
                     const float* unary, const std::uint32_t* candidates,
                     std::uint32_t* proposals) {
  const auto t = std::size_t(threadIdx.x);
  __shared__ float reduce[256];
  __shared__ float scores[K];
  __shared__ std::uint32_t previous;
  if (!t)
    previous = anchor;
  __syncthreads();
  for (std::size_t row = 0; row < B - 1; ++row) {
    const float gate =
        previous < 152064
            ? float(pred[std::size_t(previous) * R + t]) *
                  float(hip_bfloat16(hidden_projection[row * R + t]))
            : NAN;
    for (std::size_t c = 0; c < K; ++c) {
      const auto id = candidates[row * K + c];
      reduce[t] =
          id < 152064 ? gate * float(succ[std::size_t(id) * R + t]) : NAN;
      __syncthreads();
      for (std::size_t step = 128; step; step /= 2) {
        if (t < step)
          reduce[t] += reduce[t + step];
        __syncthreads();
      }
      if (!t)
        scores[c] = unary[row * K + c] + reduce[0];
      __syncthreads();
    }
    if (!t) {
      float best = -INFINITY;
      std::uint32_t winner = UINT32_MAX;
      for (std::size_t c = 0; c < K; ++c)
        if (isfinite(scores[c]) && scores[c] > best) {
          best = scores[c];
          winner = candidates[row * K + c];
        }
      previous = proposals[row] = winner;
    }
    __syncthreads();
  }
}
}  // namespace
void DFlashTap(const float* hidden, void* taps, std::size_t rows,
               std::size_t slot, hipStream_t stream) {
  if (!rows || rows > 512 || slot >= 5)
    throw std::invalid_argument("invalid target tap geometry");
  Tap<<<(rows * H + 255) / 256, 256, 0, stream>>>(
      hidden, static_cast<hip_bfloat16*>(taps), rows, slot);
}
void DFlashRMS(const float* hidden, const float* weight, void* output,
               std::size_t rows, hipStream_t stream) {
  Norm<<<rows, 256, 0, stream>>>(hidden, weight,
                                 static_cast<hip_bfloat16*>(output));
}
void DFlashConv(const void* input, const float* dynamic, const void* base,
                void* output, bool post, hipStream_t stream) {
  Conv<<<dim3((H + 255) / 256, B), 256, 0, stream>>>(
      static_cast<const hip_bfloat16*>(input), dynamic,
      static_cast<const hip_bfloat16*>(base),
      static_cast<hip_bfloat16*>(output), post);
}
void DFlashResidual(float* hidden, const void* update, hipStream_t stream) {
  Residual<<<(B * H + 255) / 256, 256, 0, stream>>>(
      hidden, static_cast<const hip_bfloat16*>(update));
}
void DFlashAttention(const float* query, const float* key, const float* value,
                     void* output, std::size_t layer, std::size_t context,
                     std::size_t capacity, float* scores, hipStream_t stream) {
  if (layer >= 5 || context + B > capacity)
    throw std::invalid_argument("draft attention exceeds cache");
  Attention<<<dim3(28, B), 256, 0, stream>>>(
      query, key, value, static_cast<hip_bfloat16*>(output), layer, context + B,
      capacity, scores);
}
void DFlashGatherHead(const void* target, const std::uint32_t* vocabulary,
                      void* output, hipStream_t stream) {
  Gather<<<dim3((H + 255) / 256, V), 256, 0, stream>>>(
      static_cast<const hip_bfloat16*>(target), vocabulary,
      static_cast<hip_bfloat16*>(output));
}
void DFlashSelect(const float* logits, const float* hidden_projection,
                  const void* predecessor, const void* successor,
                  const std::uint32_t* vocabulary, std::uint32_t anchor,
                  std::uint32_t* proposals, float* unary,
                  std::uint32_t* candidates, hipStream_t stream) {
  TopK<<<B - 1, 256, 0, stream>>>(logits, vocabulary, unary, candidates);
  Walk<<<1, 256, 0, stream>>>(hidden_projection,
                              static_cast<const hip_bfloat16*>(predecessor),
                              static_cast<const hip_bfloat16*>(successor),
                              anchor, unary, candidates, proposals);
}
}  // namespace gufo::models::vibevoice::hip
