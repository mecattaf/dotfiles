// SPDX-License-Identifier: Apache-2.0
// The weight-source abstraction and the dev route over a converted GGUF.
#include "source.hpp"

#include <cstring>
#include <stdexcept>
#include <utility>
#include <vector>

#include "protocol.hpp"

namespace reax::gemma {
namespace {

constexpr std::string_view kReleaseRevision = "5fe7ccea482bc7d63c65296eae1df5763ce04564";

class GgufSource final : public WeightSource {
 public:
  GgufSource(std::shared_ptr<const ::gufo::core::GgufReader> reader, GemmaPart part)
      : reader_(std::move(reader)), part_(part) {
    if (!reader_) {
      throw std::invalid_argument("Gemma GGUF source needs an open reader");
    }
    if (reader_->GetMetadataString("reax.part") != PartName(part_) ||
        reader_->GetMetadataString("reax.release_revision") != kReleaseRevision) {
      throw std::runtime_error(
          "Gemma member identity/revision does not match the pinned release");
    }
    if (reader_->GetMetadataString("reax.template") != "karpo-blocks-v1" ||
        reader_->GetMetadataString("reax.attention") != "bidirectional") {
      throw std::runtime_error(
          "GGUF is not an explicit bidirectional karpo decision checkpoint");
    }
    std::string error;
    auto weights = native_donor::ModelWeights::Bind(*reader_, &error);
    if (!weights) {
      throw std::runtime_error(error);
    }
    weights_ = std::move(*weights);
    ValidateReleasedGeometry(weights_.config);
    const auto* head = reader_->FindTensor("reax.readout.weight");
    if (head == nullptr || head->type != ::gufo::core::GgmlType::kF32 ||
        head->dimensions != std::vector<std::uint64_t>{5376, 255}) {
      throw std::runtime_error("missing trained Gemma FP32 readout");
    }
    readout_ = {static_cast<const float*>(head->data), std::size_t{255} * 5376};
  }

  const native_donor::ModelWeights& Weights() const override { return weights_; }
  std::span<const float> Readout() const override { return readout_; }
  std::span<const ::gufo::core::GgufMappedRegion> Regions() const override {
    return reader_->GetMappedRegions();
  }
  void Materialize(const native_donor::TensorRef& tensor,
                   std::span<std::uint8_t> out) const override {
    if (tensor.empty() || IsDerived(tensor) || out.size() != tensor.SizeBytes()) {
      throw std::invalid_argument("Gemma GGUF source: bad tensor or buffer for " +
                                  std::string(tensor.name));
    }
    std::memcpy(out.data(), tensor.data, out.size());
  }
  std::unique_ptr<native_donor::Tokenizer> CreateTokenizer() const override {
    std::string error;
    auto tokenizer = native_donor::Tokenizer::CreateFromGguf(*reader_, &error);
    if (!tokenizer) {
      throw std::runtime_error(error);
    }
    return tokenizer;
  }
  void ValidateDecisionConfig(const Value& decision_config) const override {
    ValidateSidecar(*reader_, decision_config);
  }
  void ValidatePrecision(ArtifactPrecision precision) const override {
    ValidateArtifactPrecision(*reader_, precision);
  }
  std::string Describe() const override {
    const auto regions = reader_->GetMappedRegions();
    return "gguf " + (regions.empty() ? std::string("(memory)")
                                      : regions.front().source_path.string());
  }

 private:
  std::shared_ptr<const ::gufo::core::GgufReader> reader_;
  GemmaPart part_;
  native_donor::ModelWeights weights_;
  std::span<const float> readout_;
};

}  // namespace

const char* PartName(GemmaPart part) noexcept {
  return part == GemmaPart::kUtopia ? "utopia" : "karpo";
}

void ValidateReleasedGeometry(const native_donor::Config& c) {
  if (c.num_layers != 60 || c.hidden_size != 5376 || c.ffn_size != 21504 ||
      c.num_heads != 32 || c.head_dim_global != 512 || c.head_dim_sliding != 256 ||
      c.sliding_window != 1024 || c.final_logit_softcap != 30.0F || c.HasExperts()) {
    throw std::runtime_error("Gemma member does not have the released dense 31B geometry");
  }
}

std::unique_ptr<WeightSource> OpenGgufSource(
    std::shared_ptr<const ::gufo::core::GgufReader> reader, GemmaPart part) {
  return std::make_unique<GgufSource>(std::move(reader), part);
}

}  // namespace reax::gemma
