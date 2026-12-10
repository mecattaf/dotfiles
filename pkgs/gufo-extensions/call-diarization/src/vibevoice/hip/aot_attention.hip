// Modified from mecattaf/granite-gufo-extension
// bbb2157d8d72182dd72f59cc7f75ba39571609a0, src/granite/native_ops.hip,
// Apache-2.0; see LICENSE.granite. Changes: Qwen2.5 head-major retained KV,
// explicit BF16 packing and bounded chunked prefill. This is native AOTriton,
// without Torch/Python inference.
#include <aotriton/flash.h>

#include <cmath>

#include "aot_attention.hpp"

namespace gufo::models::vibevoice::hip {
namespace {
__global__ void Pack(const float* q, const float* k, const float* v,
                     hip_bfloat16* query, hip_bfloat16* keys,
                     hip_bfloat16* values, std::size_t rows, std::size_t start,
                     std::size_t layer, std::size_t capacity) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < rows * 3584)
    query[i] = hip_bfloat16(q[i]);
  if (i < rows * 512) {
    const auto row = i / 512, head = i % 512 / 128, d = i % 128;
    const auto at = ((layer * 4 + head) * capacity + start + row) * 128 + d;
    keys[at] = hip_bfloat16(k[i]);
    values[at] = hip_bfloat16(v[i]);
  }
}
__global__ void Mask(hip_bfloat16* out, std::size_t rows, std::size_t keys,
                     std::size_t stride, std::size_t start) {
  const auto i = std::size_t(blockIdx.x) * blockDim.x + threadIdx.x;
  if (i < rows * stride)
    out[i] = hip_bfloat16(i % stride < keys && i % stride <= start + i / stride
                              ? 0.F
                              : -INFINITY);
}
}  // namespace
struct AotAttention::Impl {
  explicit Impl(std::size_t capacity)
      : capacity(capacity),
        query(512 * 3584),
        keys(28 * 512 * capacity),
        values(28 * 512 * capacity),
        counter(1) {}
  void Call(void* output, std::size_t rows, std::size_t start,
            std::size_t layer, hipStream_t stream, std::size_t query_offset) {
    using namespace aotriton;
    using namespace aotriton::v3::flash;
    const auto count = start + rows;
    const auto qview = [rows](const void* data) {
      return T4(reinterpret_cast<intptr_t>(data), {1, 28, rows, 128},
                {rows * 3584, 128, 3584, 1}, DType::kBFloat16);
    };
    const auto kvview = [&](const void* data) {
      return T4(reinterpret_cast<intptr_t>(data), {1, 4, count, 128},
                {4 * capacity * 128, capacity * 128, 128, 1}, DType::kBFloat16);
    };
    attn_fwd_params p;
    p.Q = qview(query.get() + query_offset * 3584);
    p.K = kvview(keys.get() + layer * 512 * capacity);
    p.V = kvview(values.get() + layer * 512 * capacity);
    p.Out = qview(output);
    p.Sm_scale = 0.08838834764831844F;
    p.L = T2::get_null_tensor(DType::kFloat32);
    p.Max_seqlen_q = static_cast<int>(rows);
    p.Max_seqlen_k = static_cast<int>(count);
    p.dropout_p = 0.F;
    static const std::int64_t zero = 0;
    p.philox_seed_ptr = T0(reinterpret_cast<intptr_t>(&zero), DType::kInt64);
    p.philox_offset1 = T0(reinterpret_cast<intptr_t>(&zero), DType::kInt64);
    p.philox_offset2 = 0;
    p.philox_seed_output = T0::get_null_tensor(DType::kUInt64);
    p.philox_offset_output = T0::get_null_tensor(DType::kUInt64);
    p.encoded_softmax = T4::get_null_tensor(DType::kBFloat16);
    p.persistent_atomic_counter = T0::get_null_tensor(DType::kInt32);
    p.causal_type = CausalType::None;
    if (!start && rows > 1) {
      p.causal_type = CausalType::WindowedAttention;
      p.window_left = WindowValue::TopLeftAligned;
      p.window_right = WindowValue::TopLeftAligned;
      Check(hipMemsetAsync(counter.get(), 0, sizeof(std::uint32_t), stream),
            "clear native AOTriton causal counter");
      p.persistent_atomic_counter =
          T0(reinterpret_cast<intptr_t>(counter.get()), DType::kInt32);
    } else if (rows > 1) {
      const auto stride = (count + 7) / 8 * 8;
      if (bias.size() < rows * stride)
        bias.Reset(rows * stride);
      Mask<<<(rows * stride + 255) / 256, 256, 0, stream>>>(
          bias.get(), rows, count, stride, start);
      p.B = T4(reinterpret_cast<intptr_t>(bias.get()), {1, 28, rows, count},
               {0, 0, stride, 1}, DType::kBFloat16);
    }
    Check(attn_fwd(p, attn_fwd_params::kVersion, aotriton::Stream(stream)),
          "native VibeVoice AOTriton attention");
  }
  std::size_t capacity;
  Buffer<hip_bfloat16> query, keys, values, bias;
  Buffer<std::uint32_t> counter;
};
AotAttention::AotAttention(std::size_t capacity)
    : impl_(std::make_unique<Impl>(capacity)) {}
AotAttention::~AotAttention() = default;
void AotAttention::Run(const float* q, const float* k, const float* v,
                       void* output, std::size_t rows, std::size_t start,
                       std::size_t layer, hipStream_t stream, bool verify) {
  if (!q || !k || !v || !output || !rows || rows > 512 || layer >= 28 ||
      start > impl_->capacity || rows > impl_->capacity - start)
    throw std::invalid_argument("invalid native AOTriton attention geometry");
  Pack<<<(rows * 3584 + 255) / 256, 256, 0, stream>>>(
      q, k, v, impl_->query.get(), impl_->keys.get(), impl_->values.get(), rows,
      start, layer, impl_->capacity);
  if (verify && start && rows > 1) {
    // Keep each target verification row on its ordinary Q1/no-bias dispatch.
    for (std::size_t row = 0; row < rows; ++row)
      impl_->Call(static_cast<hip_bfloat16*>(output) + row * 3584, 1,
                  start + row, layer, stream, row);
  } else
    impl_->Call(output, rows, start, layer, stream, 0);
}
}  // namespace gufo::models::vibevoice::hip
