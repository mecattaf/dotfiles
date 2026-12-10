#pragma once
#include "device.hpp"
namespace gufo::models::vibevoice::hip {
void DFlashTap(const float* hidden, void* taps, std::size_t rows,
               std::size_t slot, hipStream_t stream);
void DFlashRMS(const float* hidden, const float* weight, void* output,
               std::size_t rows, hipStream_t stream);
void DFlashConv(const void* input, const float* dynamic, const void* base,
                void* output, bool post, hipStream_t stream);
void DFlashResidual(float* hidden, const void* update, hipStream_t stream);
void DFlashAttention(const float* query, const float* key, const float* value,
                     void* output, std::size_t layer, std::size_t context,
                     std::size_t capacity, float* scores, hipStream_t stream);
void DFlashGatherHead(const void* target, const std::uint32_t* vocabulary,
                      void* output, hipStream_t stream);
void DFlashSelect(const float* logits, const float* hidden_projection,
                  const void* predecessor, const void* successor,
                  const std::uint32_t* vocabulary, std::uint32_t anchor,
                  std::uint32_t* proposals, float* unary,
                  std::uint32_t* candidates, hipStream_t stream);
}  // namespace gufo::models::vibevoice::hip
