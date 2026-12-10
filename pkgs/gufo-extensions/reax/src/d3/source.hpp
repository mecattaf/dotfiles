// SPDX-License-Identifier: MIT
// Where the D3-Ultra member's weights come from.
//
// Release route: the official part directory part-d3u of
// decisionmodels/REAX-1.4@5fe7ccea, read as released (BF16 safetensors, the
// FP32 readout, tokenizer.json, config.json, decision_config.json; the
// Python files in the directory are never opened). Each tensor is produced
// at load exactly as the qualified Q8 GGUF holds it: tools/convert_d3_gufo.py
// (llama.cpp conversion/qwen.py Qwen3_5TextModel at 1579b025, BF16 output,
// transforms computed in FP32 by torch 2.13) followed by llama-quantize Q8_0
// with the conservative map of preparation/d3-q8-conservative-plan.json.
// Dev route: a converted GGUF, read exactly as the engine did before.
//
// Engine contract (the narrowest hook; see Engine notes in source.cpp):
//  - every tensor the engine reads is found by its GGUF name with Find();
//    type, dimensions (ne0 first) and size_bytes are those of the GGUF;
//  - `mapped` non-null: the bytes are verbatim inside Regions() and may be
//    uploaded with gufo::hip::WeightUpload::CopyMapped(mapped, size_bytes);
//  - `mapped` null: only Materialize() produces the bytes, one tensor at a
//    time, into a host buffer of size_bytes (at most 95 MB for D3), which
//    the engine then copies to its device allocation;
//  - Readout() and OutputNorm() are host FP32 views the engine reads on the
//    CPU, valid for the source's lifetime.
// Materialize drops the source pages it reads from this process (the page
// cache keeps them), so a load holds about one tensor of host memory.
#pragma once

#include <gufo/ext/families/qwen/text/tokenizer.hpp>
#include <gufo/ext/gguf_reader.hpp>

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <vector>

#include "artifact.hpp"

namespace reax::d3 {

/// One tensor the D3 engine reads, named, typed and shaped as in the
/// qualified GGUF.
struct SourceTensor {
  std::string name;
  gufo::core::GgmlType type{gufo::core::GgmlType::kF32};
  std::vector<std::uint64_t> dimensions;  ///< GGUF order: ne0 (row length) first.
  std::size_t size_bytes{0};
  /// Verbatim bytes inside Regions(), or nullptr for a derived tensor.
  const void* mapped{nullptr};

  [[nodiscard]] std::uint64_t ElementCount() const noexcept;
};

/// The trained decision head's contract (GGUF reax.* metadata, or the part's
/// decision_config.json).
struct DecisionContract {
  std::vector<std::string> codes;                 ///< 255, trained row order.
  std::vector<std::uint32_t> token_ids;           ///< 255 single-token ids.
  std::vector<std::uint64_t> temperature_bounds;  ///< {1, 4, 16}.
  std::vector<double> temperatures;               ///< {1.046, 1, 1, 1}.
};

class WeightSource {
 public:
  virtual ~WeightSource() = default;

  /// Every tensor the engine reads (851 for D3-Ultra), each once.
  [[nodiscard]] virtual std::span<const SourceTensor> Tensors() const = 0;
  /// nullptr when the source has no such tensor.
  [[nodiscard]] virtual const SourceTensor* Find(std::string_view name) const = 0;
  /// The mapped files that `mapped` pointers address (WeightUpload::Create).
  [[nodiscard]] virtual std::span<const gufo::core::GgufMappedRegion> Regions()
      const = 0;
  /// Writes the size_bytes bytes of `tensor`, which must be one of
  /// Tensors(), into `out` (exactly that size). Works for verbatim tensors
  /// too. Throws std::invalid_argument or std::runtime_error.
  virtual void Materialize(const SourceTensor& tensor,
                           std::span<std::uint8_t> out) const = 0;
  /// The trained FP32 readout, [255][5120] row-major.
  [[nodiscard]] virtual std::span<const float> Readout() const = 0;
  /// output_norm.weight as the engine reads it (FP32 [5120], already +1).
  [[nodiscard]] virtual std::span<const float> OutputNorm() const = 0;
  [[nodiscard]] virtual const DecisionContract& Contract() const = 0;
  /// A tokenizer over D3's 248,320-entry vocabulary.
  [[nodiscard]] virtual std::unique_ptr<gufo::tokenization::QwenTokenizer>
  CreateTokenizer() const = 0;
  /// The precision the projections are in. The release route provides
  /// kQ8Candidate (the conservative Q8_0 map, quantized at load).
  [[nodiscard]] virtual ArtifactPrecision Precision() const = 0;
  /// "gguf <path>" or "part <directory>".
  [[nodiscard]] virtual std::string Describe() const = 0;
};

/// Dev route. Runs ValidateArtifact(reader, precision) and the engine's
/// qwen35.* geometry checks; every tensor is verbatim in the GGUF mapping
/// (Materialize is a plain copy from it, for tests). Throws
/// std::runtime_error.
[[nodiscard]] std::unique_ptr<WeightSource> OpenGgufSource(
    std::shared_ptr<const gufo::core::GgufReader> reader,
    ArtifactPrecision precision);

struct PartOptions {
  /// Materialize workers; 0 means std::thread::hardware_concurrency().
  std::size_t threads{0};
};

/// Release route: an official part-d3u directory. CPU-only and cheap: maps
/// the shards (every header and tensor extent bounds-checked), checks
/// config.json against the released geometry, decision_config.json, the
/// pinned readout bytes (SHA-256 of the 5 MB readout file) and every text
/// tensor's name, dtype and shape. Of the model shards it reads only
/// output_norm (10 KB) and the headers. Throws std::runtime_error.
[[nodiscard]] std::unique_ptr<WeightSource> OpenPartSource(
    const std::filesystem::path& directory, PartOptions options = {});

/// The V-head reorder the converter applies to linear-attention tensors
/// (llama.cpp _LinearAttentionVReorderBase._reorder_v_heads): D3's 48 value
/// heads are stored grouped by their 16 key heads in the release
/// (hf = 3 k + j) and tiled in the GGUF (native = 16 j + k).
[[nodiscard]] constexpr std::size_t HfValueHead(std::size_t native) noexcept {
  return (native % 16) * 3 + native / 16;
}
[[nodiscard]] constexpr std::size_t NativeValueHead(std::size_t hf) noexcept {
  return (hf % 3) * 16 + hf / 3;
}

/// -exp(x) as torch 2.13 computes it in FP32 on x86-64 without MKL
/// (Sleef_expf*_u10 through ATen's Vectorized<float>::exp), which is what
/// the converter wrote into blk.N.ssm_a. glibc's expf differs by one ulp on
/// 223 of the 2,304 released A_log values, so the exact algorithm matters.
[[nodiscard]] float NegatedTorchExp(float x) noexcept;

namespace detail {
/// The engine's tensors for a precision, in the qualified GGUF's order, with
/// type, dimensions and size_bytes filled and `mapped` null.
[[nodiscard]] std::vector<SourceTensor> D3Layout(ArtifactPrecision precision);
}  // namespace detail

}  // namespace reax::d3
