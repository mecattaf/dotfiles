#include <hip/hip_bfloat16.h>

#include <cmath>

#include "audio_ops.hpp"

namespace gufo::models::vibevoice::hip {
namespace {
__device__ float B(float x) {
  return static_cast<float>(hip_bfloat16(x));
}
__global__ void ToBf16(const float* x, hip_bfloat16* o, std::size_t n) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < n)
    o[i] = hip_bfloat16(x[i]);
}
__global__ void Im2Col(const float* x, const float* cache, hip_bfloat16* out,
                       std::size_t channels, std::size_t kernel,
                       std::size_t stride, std::size_t first,
                       std::size_t rows) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i >= rows * channels * kernel)
    return;
  const auto ck = i % (channels * kernel);
  const auto row = i / (channels * kernel);
  const auto c = ck / kernel, k = ck % kernel;
  const auto t = static_cast<std::int64_t>((first + row) * stride + k) -
                 static_cast<std::int64_t>(kernel - stride);
  out[i] = hip_bfloat16(
      t < 0
          ? cache[(static_cast<std::int64_t>(kernel - stride) + t) * channels +
                  c]
          : x[std::size_t(t) * channels + c]);
}
__global__ void CacheUpdate(const float* x, const float* old, float* next,
                            std::size_t rows, std::size_t c, std::size_t left) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i >= left * c)
    return;
  const auto t = static_cast<std::int64_t>(rows) -
                 static_cast<std::int64_t>(left) +
                 static_cast<std::int64_t>(i / c);
  next[i] = t < 0 ? old[(static_cast<std::int64_t>(left) + t) * c + i % c]
                  : x[std::size_t(t) * c + i % c];
}
__global__ void Depthwise(const float* x, const float* cache,
                          const hip_bfloat16* w, const float* b, float* out,
                          std::size_t rows, std::size_t c, std::size_t kernel) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i >= rows * c)
    return;
  const auto channel = i % c;
  const auto row = i / c;
  float sum = 0;
  for (std::size_t k = 0; k < kernel; ++k) {
    const auto t = static_cast<std::int64_t>(row + k) -
                   static_cast<std::int64_t>(kernel - 1);
    const float v =
        t < 0 ? cache[(static_cast<std::int64_t>(kernel - 1) + t) * c + channel]
              : x[std::size_t(t) * c + channel];
    sum = fmaf(v, static_cast<float>(w[channel * kernel + k]), sum);
  }
  out[i] = B(B(sum) + b[channel]);
}
__global__ void Bias(float* x, const float* b, std::size_t n, std::size_t c,
                     bool round_input) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < n)
    x[i] = B((round_input ? B(x[i]) : x[i]) + b[i % c]);
}
__global__ void Gelu(const float* x, const float* b, hip_bfloat16* out,
                     std::size_t n, std::size_t c, bool round_input) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < n) {
    const float v = B((round_input ? B(x[i]) : x[i]) + b[i % c]);
    out[i] = hip_bfloat16(0.5F * v * (1.0F + erff(v * 0.7071067811865475F)));
  }
}
__global__ void Residual(float* h, const float* u, const float* b,
                         const float* scale, std::size_t n, std::size_t c) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < n) {
    float v = u[i];
    if (b)
      v = B(v + b[i % c]);
    if (scale)
      v = B(v * scale[i % c]);
    h[i] = B(h[i] + v);
  }
}
__global__ void Sum(const float* a, const float* b, float* o, std::size_t n) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < n)
    o[i] = B(a[i] + b[i]);
}
__device__ uint4 Philox(std::uint64_t index, std::uint64_t seed) {
  uint4 c{static_cast<unsigned>(index), static_cast<unsigned>(index >> 32), 0,
          0};
  unsigned k0 = static_cast<unsigned>(seed),
           k1 = static_cast<unsigned>(seed >> 32);
  for (int r = 0; r < 10; ++r) {
    const auto a = 0xD2511F53ULL * c.x;
    const auto b = 0xCD9E8D57ULL * c.z;
    c = {static_cast<unsigned>(b >> 32) ^ c.y ^ k0, static_cast<unsigned>(b),
         static_cast<unsigned>(a >> 32) ^ c.w ^ k1, static_cast<unsigned>(a)};
    k0 += 0x9E3779B9U;
    k1 += 0xBB67AE85U;
  }
  return c;
}
__device__ float Normal(std::uint64_t index, std::uint64_t seed) {
  const auto u = Philox(index, seed);
  const double a = (double(u.x) + 0.5) / 4294967296.0;
  const double b = (double(u.y) + 0.5) / 4294967296.0;
  return static_cast<float>(sqrt(-2.0 * log(a)) * cos(6.283185307179586 * b));
}
__global__ void Noise(float* a, const float* captured, std::size_t n,
                      std::uint64_t seed, std::size_t offset,
                      std::uint64_t rng_offset) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i >= n)
    return;
  const float noise = captured
                          ? captured[offset + i]
                          : B(B(0.625F * B(Normal(rng_offset, seed))) *
                              B(Normal(rng_offset + offset + i + 1, seed)));
  a[i] = B(a[i] + noise);
}
// Qwen2.5 has QKV bias, no q/k RMSNorm, ordinary split-half RoPE.
// Preserve BF16 boundaries: projection+bias, cos/sin, products, sum.
__global__ void Qwen2RoPE(float* q, float* k, float* v, const float* qb,
                          const float* kb, const float* vb, std::size_t rows,
                          std::uint32_t start, std::uint32_t layer,
                          std::uint32_t capacity, float* kc, float* vc) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  constexpr std::size_t qwidth = 3584, kvwidth = 512, dim = 128, half = 64;
  if (i < rows * qwidth / 2) {
    const auto row = i / (qwidth / 2), head = (i % (qwidth / 2)) / half,
               d = i % half;
    const auto at = row * qwidth + head * dim + d;
    const float a = B(q[at] + qb[head * dim + d]),
                b = B(q[at + half] + qb[head * dim + d + half]);
    const float freq = powf(1000000.0F, -2.0F * float(d) / float(dim));
    const float angle = float(start + row) * freq;
    const float co = B(cosf(angle)), si = B(sinf(angle));
    q[at] = B(B(a * co) + B(-b * si));
    q[at + half] = B(B(b * co) + B(a * si));
  }
  if (i < rows * kvwidth / 2) {
    const auto row = i / (kvwidth / 2), head = (i % (kvwidth / 2)) / half,
               d = i % half;
    const auto at = row * kvwidth + head * dim + d;
    const float a = B(k[at] + kb[head * dim + d]),
                b = B(k[at + half] + kb[head * dim + d + half]);
    const float angle =
        float(start + row) * powf(1000000.0F, -2.0F * float(d) / float(dim));
    const float co = B(cosf(angle)), si = B(sinf(angle));
    k[at] = B(B(a * co) + B(-b * si));
    k[at + half] = B(B(b * co) + B(a * si));
    v[at] = B(v[at] + vb[head * dim + d]);
    v[at + half] = B(v[at + half] + vb[head * dim + d + half]);
    const auto dst =
        ((std::size_t(layer) * 4 + head) * capacity + start + row) * dim + d;
    if (kc && vc) {
      kc[dst] = k[at];
      kc[dst + half] = k[at + half];
      vc[dst] = v[at];
      vc[dst + half] = v[at + half];
    }
  }
}
}  // namespace
void FloatToBfloat16(const float* x, void* o, std::size_t n, hipStream_t st) {
  ToBf16<<<(n + 255) / 256, 256, 0, st>>>(x, static_cast<hip_bfloat16*>(o), n);
}
void AudioIm2Col(const float* x, const float* cache, void* out, std::size_t,
                 std::size_t c, std::size_t k, std::size_t s, std::size_t first,
                 std::size_t rows, hipStream_t stream) {
  Im2Col<<<(rows * c * k + 255) / 256, 256, 0, stream>>>(
      x, cache, static_cast<hip_bfloat16*>(out), c, k, s, first, rows);
}
void AudioCacheUpdate(const float* x, const float* old, float* next,
                      std::size_t rows, std::size_t c, std::size_t left,
                      hipStream_t stream) {
  if (left)
    CacheUpdate<<<(left * c + 255) / 256, 256, 0, stream>>>(x, old, next, rows,
                                                            c, left);
}
void AudioDepthwise(const float* x, const float* cache, const void* w,
                    const float* b, float* out, std::size_t rows, std::size_t c,
                    std::size_t k, hipStream_t stream) {
  Depthwise<<<(rows * c + 255) / 256, 256, 0, stream>>>(
      x, cache, static_cast<const hip_bfloat16*>(w), b, out, rows, c, k);
}
void AudioBias(float* x, const float* b, std::size_t r, std::size_t c,
               hipStream_t st, bool round_input) {
  Bias<<<(r * c + 255) / 256, 256, 0, st>>>(x, b, r * c, c, round_input);
}
void AudioGelu(const float* x, const float* b, void* o, std::size_t r,
               std::size_t c, hipStream_t st, bool round_input) {
  Gelu<<<(r * c + 255) / 256, 256, 0, st>>>(x, b, static_cast<hip_bfloat16*>(o),
                                            r * c, c, round_input);
}
void AudioScaledResidual(float* h, const float* u, const float* b,
                         const float* g, std::size_t r, std::size_t c,
                         hipStream_t st) {
  Residual<<<(r * c + 255) / 256, 256, 0, st>>>(h, u, b, g, r * c, c);
}
void AudioSum(const float* a, const float* b, float* o, std::size_t n,
              hipStream_t st) {
  Sum<<<(n + 255) / 256, 256, 0, st>>>(a, b, o, n);
}
void AudioNoise(float* a, const float* captured, std::size_t n,
                std::uint64_t seed, std::size_t off, hipStream_t st,
                std::uint64_t rng_offset) {
  Noise<<<(n + 255) / 256, 256, 0, st>>>(a, captured, n, seed, off, rng_offset);
}
void TextQwen2BiasRoPE(float* q, float* k, float* v, const float* qb,
                       const float* kb, const float* vb, std::size_t rows,
                       std::uint32_t start, std::uint32_t layer,
                       std::uint32_t cap, float* kc, float* vc,
                       hipStream_t st) {
  Qwen2RoPE<<<(rows * 3584 / 2 + 255) / 256, 256, 0, st>>>(
      q, k, v, qb, kb, vb, rows, start, layer, cap, kc, vc);
}
}  // namespace gufo::models::vibevoice::hip
