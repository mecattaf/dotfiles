// SPDX-License-Identifier: Apache-2.0
// Where a Gemma member's weights come from. The release route reads an
// official part directory of decisionmodels/REAX-1.4@5fe7ccea (no converted
// files): Utopia is quantized to Q8_0 at load, byte-identical to the
// qualified GGUF that llama-quantize made, and Karpo's compressed-tensors
// NVFP4 projections pass through verbatim. The dev route reads a converted
// GGUF exactly as the member did before.
//
// Upload contract (for the engine): every TensorRef of Weights() is either
//  - addressed: `shard` and `file_offset` locate its bytes in Regions()[shard]
//    (gufo::hip::WeightUpload::Copy), and `data` points at them in the
//    mapping; packed NVFP4 TensorRefs are addressed, and their nv_scales
//    point into the same mappings (WeightUpload::CopyMapped); or
//  - derived: `shard == kDerivedShard`. Its bytes exist in no file; only
//    Materialize() produces them, one tensor at a time, into a buffer of
//    SizeBytes(). `data` is then an opaque non-null identity inside the
//    source, not readable tensor bytes, and `file_offset` is an index.
// Peak host memory of a load therefore stays at one tensor plus the
// quantizer's chunk working set; Materialize drops the source pages it reads
// from this process (the page cache keeps them).
#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <gufo/ext/gguf_reader.hpp>
#include <memory>
#include <span>
#include <string>

#include "core.hpp"
#include "decision_contract.hpp"
#include "tokenizer.hpp"
#include "weights.hpp"

namespace reax::gemma {

enum class GemmaPart { kUtopia, kKarpo };

[[nodiscard]] const char* PartName(GemmaPart part) noexcept;

/// TensorRef::shard of a tensor that only WeightSource::Materialize produces.
inline constexpr std::uint32_t kDerivedShard = 0xFFFFFFFFU;

/// Karpo's packed projections have no GGUF type: their TensorRef::type is
/// this placeholder, which no projection kernel accepts, and the nv_ fields
/// define the format (RowBytes() is cols / 2).
inline constexpr ::gufo::core::GgmlType kPackedNvfp4Type = ::gufo::core::GgmlType::kI32;

class WeightSource {
 public:
  virtual ~WeightSource() = default;

  /// Bound and validated like native_donor::ModelWeights::Bind validates a
  /// GGUF, plus the released dense 31B geometry.
  [[nodiscard]] virtual const native_donor::ModelWeights& Weights() const = 0;
  /// The dedicated FP32 trained head, [255][5376] row-major.
  [[nodiscard]] virtual std::span<const float> Readout() const = 0;
  /// The mapped files addressed tensors (and nv_scales) live in.
  [[nodiscard]] virtual std::span<const ::gufo::core::GgufMappedRegion> Regions()
      const = 0;
  /// Writes the SizeBytes() bytes of `tensor`, which must belong to
  /// Weights(), into `out` (exactly that size). Required for derived
  /// tensors; addressed ones are copied from their mapping. Throws
  /// std::runtime_error or std::invalid_argument.
  virtual void Materialize(const native_donor::TensorRef& tensor,
                           std::span<std::uint8_t> out) const = 0;
  /// A tokenizer over this member's vocabulary.
  [[nodiscard]] virtual std::unique_ptr<native_donor::Tokenizer> CreateTokenizer()
      const = 0;
  /// Binds the profile's decision sidecar to the trained head's row order
  /// (ValidateSidecar for a GGUF; the part's own decision_config.json for a
  /// part directory). Throws std::invalid_argument.
  virtual void ValidateDecisionConfig(const Value& decision_config) const = 0;
  /// The member's artifact-precision policy (ValidateArtifactPrecision for a
  /// GGUF). A Utopia part directory provides kQ8Candidate; a Karpo part
  /// directory provides its released NVFP4 weights, accepted as
  /// kReference16 (W4A16 reference arithmetic). Throws std::runtime_error.
  virtual void ValidatePrecision(ArtifactPrecision precision) const = 0;
  /// "gguf <path>" or "part <directory>".
  [[nodiscard]] virtual std::string Describe() const = 0;

  [[nodiscard]] static bool IsDerived(const native_donor::TensorRef& tensor) noexcept {
    return tensor.shard == kDerivedShard;
  }
};

struct PartOptions {
  /// Quantizer threads; 0 means std::thread::hardware_concurrency().
  std::size_t threads{0};
};

/// Dev route. Checks the member identity the GGUF carries (reax.part,
/// release revision 5fe7ccea), the dedicated F32 readout and the released
/// geometry, as member.cpp did. Throws std::runtime_error.
[[nodiscard]] std::unique_ptr<WeightSource> OpenGgufSource(
    std::shared_ptr<const ::gufo::core::GgufReader> reader, GemmaPart part);

/// Release route: an official part directory (part-utopia or part-karpo).
/// CPU-only and cheap: maps the shards, checks config.json (and for Karpo
/// the compressed-tensors scheme in config.json and recipe.yaml: NVFP4,
/// group 16), decision_config.json, the pinned readout bytes and every
/// tensor's name, dtype and shape. No payload is read except the scalars.
/// Throws std::runtime_error.
[[nodiscard]] std::unique_ptr<WeightSource> OpenPartSource(
    const std::filesystem::path& directory, GemmaPart part, PartOptions options = {});

/// The released dense 31B geometry every REAX Gemma member has.
void ValidateReleasedGeometry(const native_donor::Config& config);

}  // namespace reax::gemma
