// SPDX-License-Identifier: MIT
// Excerpt of Gufo src/families/qwen/kernels/prefill_embed.hip at upstream
// 1c75887b (gufo-org/gufo): the paths Gemma 4 dispatches for the formats its
// loader accepts, in the gemma4 extension namespace.
#if defined(ENGINE_ENABLE_HIP)
#include <hip/hip_bfloat16.h>
#include <hip/hip_fp16.h>
#include <hip/hip_runtime.h>

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>

#include "hip/ggml/quant_ops.hpp"
#include "hip/ggml/token.hpp"

namespace reax::gemma::native_donor::ggml {

// Quant block layouts and the quant helpers come from hip/ggml/quant_ops.hpp.
__global__ void BatchedEmbeddingLookupKernel(
    const void* __restrict__ table, ::gufo::core::GgmlType type,
    const std::uint32_t* __restrict__ token_ids, float* __restrict__ out_hidden,
    std::size_t batch_size, std::size_t hidden_size) {
  const std::size_t b = blockIdx.y;
  if (b >= batch_size)
    return;
  const std::size_t tid = (blockIdx.x * blockDim.x) + threadIdx.x;
  if (tid >= hidden_size)
    return;

  const std::uint32_t tok = token_ids[b];
  float* out_row = out_hidden + (b * hidden_size);
  const std::size_t row_off = static_cast<std::size_t>(tok) * hidden_size;

  if (type == ::gufo::core::GgmlType::kBF16) {
    const auto* table_bf16 = static_cast<const hip_bfloat16*>(table);
    out_row[tid] = static_cast<float>(table_bf16[row_off + tid]);
  } else if (type == ::gufo::core::GgmlType::kF32) {
    const auto* table_f32 = static_cast<const float*>(table);
    out_row[tid] = table_f32[row_off + tid];
  } else if (type != ::gufo::core::GgmlType::kQ8_0) {
    // opt-q4kxl: the UD-Q4_K_XL shard stores token_embd.weight as Q4_K, so the
    // lookup decodes whichever block format the row actually uses instead of
    // reinterpreting it as Q8_0.
    const auto* row =
        static_cast<const std::uint8_t*>(table) +
        (static_cast<std::size_t>(tok) * QuantRowBytes(type, hidden_size));
    out_row[tid] = QuantBlockElement(type, row, tid);
  } else {
    const auto* q8 = static_cast<const Q8_0Block*>(table);
    const Q8_0Block& wblk = q8[row_off / kQ8_0BlockSize + tid / kQ8_0BlockSize];
    out_row[tid] = __half2float(wblk.d) *
                   static_cast<float>(wblk.qs[tid % kQ8_0BlockSize]);
  }
}

void LaunchBatchedEmbeddingLookup(const void* table, ::gufo::core::GgmlType type,
                                  const std::uint32_t* token_ids,
                                  float* out_hidden, std::size_t batch_size,
                                  std::size_t hidden_size, hipStream_t stream) {
  const std::size_t block_size = 256;
  const std::size_t grid_x = (hidden_size + block_size - 1) / block_size;
  const dim3 grid(static_cast<unsigned int>(grid_x),
                  static_cast<unsigned int>(batch_size));
  BatchedEmbeddingLookupKernel<<<grid, static_cast<unsigned int>(block_size), 0,
                                 stream>>>(table, type, token_ids, out_hidden,
                                           batch_size, hidden_size);
}
}  // namespace reax::gemma::native_donor::ggml
#endif  // defined(ENGINE_ENABLE_HIP)
