// SPDX-License-Identifier: MIT
#ifndef GUFO_MODELS_GEMMA4_KERNELS_ROCM_DEVICE_MODEL_HPP_
#define GUFO_MODELS_GEMMA4_KERNELS_ROCM_DEVICE_MODEL_HPP_

#include <cstddef>
#include <cstdint>
#include <functional>
#include <gufo/ext/gguf_reader.hpp>
#include <memory>
#include <span>
#include <string>
#include <vector>

#include "hip/moe.hpp"
#include "prefill_weights.hpp"
#include "weights.hpp"

namespace reax::gemma::native_donor::rocm {

/// One weight resident in device memory, still in its GGUF encoding.
struct DeviceTensor {
  void* data{nullptr};
  /// Prefill copy (PrefillWeights); `data` stays the decode source.
  void* prefill{nullptr};
  PrefillLayout prefill_layout{PrefillLayout::kNone};
  ExpertFormat prefill_format{ExpertFormat::kQ4_K};
  /// `data` holds the grouped layout (wmma_gemv.hpp), not GGUF rows.
  bool grouped{false};
  ::gufo::core::GgmlType type{::gufo::core::GgmlType::kF32};
  std::uint32_t cols{0};
  std::uint32_t rows{0};
  std::uint32_t experts{1};  ///< Stacked [rows][cols] expert matrices.
  /// compressed-tensors NVFP4 (TensorRef::nv_scales; REAX Karpo): `data`
  /// holds the packed E2M1 nibbles [rows][cols / 2] verbatim, nv_scales the
  /// E4M3FN block scales [rows][cols / 16] verbatim and nv_row_scale one
  /// FP32 1 / weight_global_scale per row (each segment's own in a fused
  /// tensor); `type` is kNvfp4Type. Projected by Nvfp4F16Gemm.
  void* nv_scales{nullptr};
  float* nv_row_scale{nullptr};
  /// The tensor's input_global_scale (the first segment's in a fused
  /// tensor); read only by the A4 activation path.
  float nv_input_global_scale{0.0F};

  [[nodiscard]] bool empty() const noexcept { return data == nullptr; }
  [[nodiscard]] bool nvfp4() const noexcept { return nv_scales != nullptr; }
  [[nodiscard]] const float* f32() const noexcept {
    return static_cast<const float*>(data);
  }
};

struct DeviceLayer {
  DeviceTensor attn_norm, attn_q, attn_k, attn_v, attn_q_norm, attn_k_norm,
      attn_output, post_attn_norm, ffn_norm, ffn_gate, ffn_up, ffn_down,
      post_ffn_norm;
  float output_scale{1.0F};
  /// attn_q, attn_k (and attn_v) stored back to back when they share a
  /// format: one projection whose rows are [q | k | v], with the separate
  /// tensors above as views into it. Empty otherwise.
  DeviceTensor attn_qkv;
  /// ffn_gate and ffn_up back to back ([gate | up] rows), likewise.
  DeviceTensor ffn_gate_up;
  // Routed experts (see LayerWeights); empty on dense models.
  DeviceTensor router, router_scale, pre_ffn_norm_2, post_ffn_norm_1,
      post_ffn_norm_2, gate_up_exps, down_exps, down_exps_scale;
};

struct DeviceDraft {
  Config config;
  DeviceTensor pre_projection, post_projection, token_embd, output_norm;
  const float* rope_factors{nullptr};
  std::vector<DeviceLayer> layers;
};

/// The DeviceTensor type tag of compressed-tensors NVFP4 projections
/// (DeviceTensor::nvfp4()). It borrows ggml's NVFP4 id as Inkling 2 Mini
/// does; the layout is compressed-tensors', never ggml's, and no GGUF tensor
/// of type 40 is accepted by the decision contract.
inline constexpr ::gufo::core::GgmlType kNvfp4Type =
    static_cast<::gufo::core::GgmlType>(40);

/// The target (and optionally its MTP drafter) resident on the GPU.
/// Projection formats with a binary16-activation prefill GEMM.
[[nodiscard]] constexpr bool HalfPrefillFormat(::gufo::core::GgmlType type) noexcept {
  return type == ::gufo::core::GgmlType::kQ4_0 || type == ::gufo::core::GgmlType::kQ5_0 ||
         type == ::gufo::core::GgmlType::kQ4_K || type == ::gufo::core::GgmlType::kQ5_K ||
         type == ::gufo::core::GgmlType::kQ6_K || type == ::gufo::core::GgmlType::kQ8_0 ||
         type == ::gufo::core::GgmlType::kF16 || type == kNvfp4Type;
}

class DeviceModel {
public:
  ~DeviceModel();
  DeviceModel(const DeviceModel&) = delete;
  DeviceModel& operator=(const DeviceModel&) = delete;

  [[nodiscard]] static std::unique_ptr<DeviceModel> Upload(
      const ModelWeights& weights, const ::gufo::core::GgufReader& reader,
      const DraftWeights* draft, const ::gufo::core::GgufReader* draft_reader,
      std::span<const std::int32_t> draft_order, PrefillWeights prefill_weights,
      std::string* error_msg = nullptr);

  /// Writes the SizeBytes() bytes of a derived tensor (TensorRef::shard ==
  /// 0xFFFFFFFF: bytes that exist in no file) into the buffer. May throw.
  using Materializer =
      std::function<void(const TensorRef&, std::span<std::uint8_t>)>;
  /// REAX weight sources (src/gemma/source.hpp). Tensors whose bytes lie in
  /// `regions` are staged from disk as in the reader overload; a derived
  /// tensor is produced by `materialize` into one reused host buffer and
  /// copied from there, one tensor at a time. `weight_bytes` is what the
  /// upload will hold on the device: it decides the placement, since the
  /// mapped files of a part directory are not the uploaded bytes.
  [[nodiscard]] static std::unique_ptr<DeviceModel> Upload(
      const ModelWeights& weights,
      std::span<const ::gufo::core::GgufMappedRegion> regions,
      std::uint64_t weight_bytes, const Materializer& materialize,
      PrefillWeights prefill_weights, std::string* error_msg = nullptr);

  [[nodiscard]] const Config& config() const noexcept { return config_; }
  [[nodiscard]] std::uint32_t vocab_size() const noexcept { return vocab_; }
  [[nodiscard]] const DeviceTensor& token_embd() const noexcept {
    return token_embd_;
  }
  [[nodiscard]] const DeviceTensor& output() const noexcept { return output_; }
  [[nodiscard]] const DeviceTensor& output_norm() const noexcept {
    return output_norm_;
  }
  /// Global-layer rope divisors, [head_dim_global / 2] on the device.
  [[nodiscard]] const float* rope_factors() const noexcept {
    return rope_factors_;
  }
  /// Leading global-layer rope pairs that turn at some position; the
  /// divisors of the others (1e30 in this checkpoint) leave them unrotated.
  [[nodiscard]] std::uint32_t global_rope_pairs() const noexcept {
    return global_rope_pairs_;
  }
  [[nodiscard]] const std::vector<DeviceLayer>& layers() const noexcept {
    return layers_;
  }
  [[nodiscard]] bool has_draft() const noexcept { return has_draft_; }
  [[nodiscard]] const DeviceDraft& draft() const noexcept { return draft_; }
  /// The token of each drafter head row when Upload stored the rows in the
  /// `draft_order` it was given (empty otherwise).
  [[nodiscard]] std::span<const std::int32_t> draft_head_tokens()
      const noexcept {
    return draft_head_tokens_;
  }
  /// The drafter head row of each token; only with draft_head_tokens().
  [[nodiscard]] std::span<const std::uint32_t> draft_head_rows()
      const noexcept {
    return draft_head_rows_;
  }
  /// Bytes of one drafter head row (a multiple of 16), with
  /// draft_head_tokens().
  [[nodiscard]] std::size_t draft_row_bytes() const noexcept {
    return draft_row_bytes_;
  }
  [[nodiscard]] std::size_t resident_bytes() const noexcept { return bytes_; }
  /// Widest reduction dimension among the projections (activation staging).
  [[nodiscard]] std::size_t max_cols() const noexcept { return max_cols_; }
  /// Widest reduction among the binary16 dense projections (0 without any):
  /// their prefill GEMM reads binary16 activation rows.
  [[nodiscard]] std::size_t max_half_cols() const noexcept {
    return max_half_cols_;
  }
  /// Whether prefill runs on binary16 activations: expert models, and dense
  /// models whose every projection has a binary16 prefill GEMM.
  [[nodiscard]] bool half_prefill() const noexcept { return half_prefill_; }

private:
  DeviceModel() = default;
  [[nodiscard]] static std::unique_ptr<DeviceModel> UploadShards(
      const ModelWeights& weights,
      const std::vector<::gufo::core::GgufMappedRegion>& shards,
      std::uint32_t shard_count, std::uint64_t placement_bytes,
      const Materializer* materialize, const DraftWeights* draft,
      std::span<const std::int32_t> draft_order, PrefillWeights prefill_weights,
      std::string* error_msg);

  Config config_;
  std::uint32_t vocab_{0};
  DeviceTensor token_embd_, output_, output_norm_;
  float* rope_factors_{nullptr};
  std::uint32_t global_rope_pairs_{0};
  std::vector<DeviceLayer> layers_;
  bool has_draft_{false};
  DeviceDraft draft_;
  std::vector<std::int32_t> draft_head_tokens_;
  std::vector<std::uint32_t> draft_head_rows_;
  std::size_t draft_row_bytes_{0};
  std::vector<void*> allocations_;
  std::size_t bytes_{0};
  std::size_t max_cols_{0};
  std::size_t max_half_cols_{0};
  bool half_prefill_{false};
};

}  // namespace reax::gemma::native_donor::rocm

#endif  // GUFO_MODELS_GEMMA4_KERNELS_ROCM_DEVICE_MODEL_HPP_
