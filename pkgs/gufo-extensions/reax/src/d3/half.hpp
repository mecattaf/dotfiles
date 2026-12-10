// SPDX-License-Identifier: MIT
#pragma once

#include <cstddef>
#include <gufo/ext/gguf_reader.hpp>

namespace reax::d3 {

// x += add (when not null); out = FP16 RMSNorm(x) * weight.
void HalfAddNorm(float* x, const float* add, const float* weight, void* out,
                 std::size_t batch, std::size_t dim, float eps);
// out (FP16) = x * sigmoid(gate), count values.
void HalfGate(const float* x, const float* gate, void* out, std::size_t count);
// Whether HalfMultiply reads weights stored as type.
bool HalfReads(gufo::core::GgmlType type);
// out (FP16) = RMSNorm(raw) * norm * silu(gate), per head of dim numbers:
// the recurrent layers' output, for an ssm_out weight read by HalfMultiply.
void HalfNormGate(const float* raw, const float* norm, const float* gate,
                  void* out, std::size_t batch, std::size_t heads,
                  std::size_t dim);
// y (FP32) = w (Q8_0, Q4_K, Q5_K, Q6_K or BF16) times x (FP16), per token. With
// a gate, y is FP16 silu(gate) * that product instead: the up projection with
// SwiGLU. With lora_b (BF16, [m][lora_k]), y also gets lora_b times lora_x
// (FP16, [batch][lora_k]): the locate adapter's B.
void HalfMultiply(gufo::core::GgmlType type, const void* w, const void* x,
                  void* y, std::size_t batch, std::size_t m, std::size_t k,
                  const float* gate = nullptr, const void* lora_b = nullptr,
                  const void* lora_x = nullptr, std::size_t lora_k = 0);
// out (FP16) = x, count values.
void HalfRound(const float* x, void* out, std::size_t count);
// out (FP16) = silu(gate) * up, count values: HalfMultiply's SwiGLU, unfused.
void HalfSwiGLU(const float* gate, const float* up, void* out,
                std::size_t count);

}  // namespace reax::d3
