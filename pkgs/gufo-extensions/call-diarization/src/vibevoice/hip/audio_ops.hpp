#pragma once
#include <hip/hip_runtime.h>

#include <cstddef>
#include <cstdint>

namespace gufo::models::vibevoice::hip {
void FloatToBfloat16(const float* input, void* output, std::size_t n,
                     hipStream_t stream);
void AudioIm2Col(const float* input, const float* cache, void* output,
                 std::size_t input_rows, std::size_t channels,
                 std::size_t kernel, std::size_t stride, std::size_t first,
                 std::size_t rows, hipStream_t stream);
void AudioCacheUpdate(const float* input, const float* old_cache, float* next,
                      std::size_t rows, std::size_t channels, std::size_t left,
                      hipStream_t stream);
void AudioDepthwise(const float* input, const float* cache, const void* weight,
                    const float* bias, float* output, std::size_t rows,
                    std::size_t channels, std::size_t kernel,
                    hipStream_t stream);
void AudioBias(float* values, const float* bias, std::size_t rows,
               std::size_t width, hipStream_t stream, bool round_input = false);
void AudioGelu(const float* values, const float* bias, void* output,
               std::size_t rows, std::size_t width, hipStream_t stream,
               bool round_input = false);
void AudioScaledResidual(float* hidden, const float* update, const float* bias,
                         const float* scale, std::size_t rows,
                         std::size_t width, hipStream_t stream);
void AudioSum(const float* first, const float* second, float* out,
              std::size_t n, hipStream_t stream);
// Stateless Philox4x32-10/Box-Muller standard normals. BF16 rounding matches
// official sigma-VAE operation boundaries; Torch's indexing/PRNG stream
// differs.
void AudioNoise(float* acoustic, const float* captured_additive, std::size_t n,
                std::uint64_t seed, std::size_t global_offset,
                hipStream_t stream, std::uint64_t rng_offset = 0);
void TextQwen2BiasRoPE(float* query, float* key, float* value, const float* qb,
                       const float* kb, const float* vb, std::size_t rows,
                       std::uint32_t start, std::uint32_t layer,
                       std::uint32_t capacity, float* key_cache,
                       float* value_cache, hipStream_t stream);
}  // namespace gufo::models::vibevoice::hip
