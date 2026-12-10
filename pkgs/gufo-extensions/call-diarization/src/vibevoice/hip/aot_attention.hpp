#pragma once
#include "device.hpp"

namespace gufo::models::vibevoice::hip {
class AotAttention {
public:
  explicit AotAttention(std::size_t capacity);
  ~AotAttention();
  void Run(const float* query, const float* key, const float* value,
           void* output_bf16, std::size_t rows, std::size_t start,
           std::size_t layer, hipStream_t stream,
           bool target_verification = false);

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
}  // namespace gufo::models::vibevoice::hip
