// SPDX-License-Identifier: MIT
// The D3 weight-source abstraction, the tensor layout the engine reads, the
// converter's FP32 exp and the dev route over a converted GGUF.
//
// Engine hook (for the integration; src/d3/engine.hip is not changed here).
// Engine::Impl keeps a std::shared_ptr<const WeightSource> instead of the
// GgufReader and changes three places:
//  1. Find(name, elements): source->Find(name), the same element-count check.
//  2. Load(): `mapped` non-null -> upload->CopyMapped(mapped, size_bytes, ...)
//     exactly as today; null -> source->Materialize(tensor, staging) into one
//     reused host std::vector<std::uint8_t>, then hipMemcpy host-to-device into
//     the same allocation (staging peaks at 94.7 MB, an FFN projection).
//  3. Constructor: WeightUpload::Create(source->Regions()); readout and
//     output_norm from source->Readout() / OutputNorm(); the GGUF metadata
//     checks move into OpenGgufSource (below), so the GGUF route keeps every
//     check it had. Engine(reader, precision) becomes
//     Engine(OpenGgufSource(reader, precision)).
// The member takes its tokenizer from CreateTokenizer() and its codes and
// trained token ids from Contract(), checking each code is one token equal to
// its trained id as it does today.
#include "source.hpp"

#include <bit>
#include <cmath>
#include <cstring>
#include <map>
#include <stdexcept>
#include <string>
#include <utility>
#include <variant>

#if defined(__FAST_MATH__)
#error "source.cpp needs IEEE arithmetic: the derived D3 tensors must equal the converter's"
#endif

namespace reax::d3 {

using gufo::core::GgmlType;

std::uint64_t SourceTensor::ElementCount() const noexcept {
  std::uint64_t count = 1;
  for (const auto dimension : dimensions) count *= dimension;
  return count;
}

namespace {

float Pow2i(int q) noexcept {
  return std::bit_cast<float>(static_cast<std::uint32_t>(q + 0x7f) << 23U);
}

}  // namespace

// Sleef 3.x xexpf (sleefsimdsp.c, the u10 variant ATen's AVX2 and AVX-512
// Vectorized<float>::exp call): Cody-Waite reduction by ln 2 with q rounded to
// nearest even, a degree-6 polynomial in fused multiply-adds, and ldexp by two
// half exponents. Every multiply-add below is a single rounding (std::fma),
// every other operation a separately rounded IEEE operation, as in the SIMD
// code. Checked against torch 2.13 on all 2,304 released A_log values.
float NegatedTorchExp(float d) noexcept {
  if (std::isnan(d)) {
    // Sleef ORs an all-ones mask into a NaN lane; negation flips the sign.
    return std::bit_cast<float>(UINT32_C(0x7FFFFFFF));
  }
  if (d < -104.0F) return -0.0F;
  if (100.0F < d) return -INFINITY;
  const float r_ln2 = 1.442695040888963407359924681001892137426645954152985934135449406931F;
  const float l2u = 0.693145751953125F;
  const float l2l = 1.428606765330187045e-06F;
  const float product = d * r_ln2;
  const int q = static_cast<int>(std::nearbyint(product));  // default rounding: to nearest even
  float s = std::fma(static_cast<float>(q), -l2u, d);
  s = std::fma(static_cast<float>(q), -l2l, s);
  float u = 0.000198527617612853646278381F;
  u = std::fma(u, s, 0.00139304355252534151077271F);
  u = std::fma(u, s, 0.00833336077630519866943359F);
  u = std::fma(u, s, 0.0416664853692054748535156F);
  u = std::fma(u, s, 0.166666671633720397949219F);
  u = std::fma(u, s, 0.5F);
  const float squared = s * s;
  u = 1.0F + std::fma(squared, u, s);
  u = u * Pow2i(q >> 1) * Pow2i(q - (q >> 1));
  return -u;
}

namespace detail {

std::size_t TensorBytes(GgmlType type, std::uint64_t elements) {
  switch (type) {
    case GgmlType::kF32: return static_cast<std::size_t>(elements) * 4;
    case GgmlType::kBF16: return static_cast<std::size_t>(elements) * 2;
    case GgmlType::kQ8_0:
      if (elements % 32 != 0) throw std::logic_error("Q8_0 tensor is not whole blocks");
      return static_cast<std::size_t>(elements / 32 * 34);
    default: throw std::logic_error("unexpected D3 tensor type");
  }
}

// The 851 tensors the engine reads, in the qualified GGUF's order (global
// tensors, then each block's tensors sorted by name), with the GGUF type the
// precision gives them: the conservative map keeps the embedding,
// ssm_alpha, ssm_beta and ssm_out in BF16 and every control and the readout
// in F32.
std::vector<SourceTensor> D3Layout(ArtifactPrecision precision) {
  const GgmlType projection =
      precision == ArtifactPrecision::kQ8Candidate ? GgmlType::kQ8_0 : GgmlType::kBF16;
  std::vector<SourceTensor> out;
  const auto add = [&](std::string name, GgmlType type, std::vector<std::uint64_t> dims) {
    SourceTensor t;
    t.name = std::move(name);
    t.type = type;
    t.dimensions = std::move(dims);
    t.size_bytes = TensorBytes(type, t.ElementCount());
    out.push_back(std::move(t));
  };
  constexpr GgmlType f32 = GgmlType::kF32, bf16 = GgmlType::kBF16;
  add("output_norm.weight", f32, {5120});
  add("reax.readout.weight", f32, {5120, 255});
  add("token_embd.weight", bf16, {5120, 248320});
  for (std::size_t i = 0; i < 64; ++i) {
    const auto at = "blk." + std::to_string(i) + ".";
    if (i % 4 == 3) {
      add(at + "attn_k.weight", projection, {5120, 1024});
      add(at + "attn_k_norm.weight", f32, {256});
      add(at + "attn_norm.weight", f32, {5120});
      add(at + "attn_output.weight", projection, {6144, 5120});
      add(at + "attn_q.weight", projection, {5120, 12288});
      add(at + "attn_q_norm.weight", f32, {256});
      add(at + "attn_v.weight", projection, {5120, 1024});
      add(at + "ffn_down.weight", projection, {17408, 5120});
      add(at + "ffn_gate.weight", projection, {5120, 17408});
      add(at + "ffn_up.weight", projection, {5120, 17408});
      add(at + "post_attention_norm.weight", f32, {5120});
    } else {
      add(at + "attn_gate.weight", projection, {5120, 6144});
      add(at + "attn_norm.weight", f32, {5120});
      add(at + "attn_qkv.weight", projection, {5120, 10240});
      add(at + "ffn_down.weight", projection, {17408, 5120});
      add(at + "ffn_gate.weight", projection, {5120, 17408});
      add(at + "ffn_up.weight", projection, {5120, 17408});
      add(at + "post_attention_norm.weight", f32, {5120});
      add(at + "ssm_a", f32, {48});
      add(at + "ssm_alpha.weight", bf16, {5120, 48});
      add(at + "ssm_beta.weight", bf16, {5120, 48});
      add(at + "ssm_conv1d.weight", f32, {4, 10240});
      add(at + "ssm_dt.bias", f32, {48});
      add(at + "ssm_norm.weight", f32, {128});
      add(at + "ssm_out.weight", bf16, {6144, 5120});
    }
  }
  return out;
}

}  // namespace detail

namespace {

std::vector<std::uint64_t> Unsigned(const gufo::core::GgufReader& reader, std::string_view key) {
  return IntegerMetadata(reader, key);
}

class GgufSource final : public WeightSource {
 public:
  GgufSource(std::shared_ptr<const gufo::core::GgufReader> reader, ArtifactPrecision precision)
      : reader_(std::move(reader)), precision_(precision) {
    if (!reader_) throw std::invalid_argument("D3 GGUF source needs an open reader");
    const auto& r = *reader_;
    ValidateArtifact(r, precision_);
    // The geometry checks Engine's constructor made on the GGUF.
    if (r.GetMetadataUint64("qwen35.embedding_length") != 5120 ||
        r.GetMetadataUint64("qwen35.block_count") != 64 ||
        r.GetMetadataUint64("qwen35.feed_forward_length") != 17408 ||
        r.GetMetadataUint64("qwen35.attention.head_count") != 24 ||
        r.GetMetadataUint64("qwen35.ssm.time_step_rank") != 48 ||
        r.GetMetadataUint64("qwen35.full_attention_interval") != 4)
      throw std::runtime_error("the model's sizes do not match its width");
    tensors_ = detail::D3Layout(precision_);
    for (std::size_t i = 0; i < tensors_.size(); ++i) {
      auto& t = tensors_[i];
      const auto* info = r.FindTensor(t.name);
      if (info == nullptr || info->type != t.type || info->dimensions != t.dimensions ||
          info->size_bytes != t.size_bytes || info->data == nullptr)
        throw std::runtime_error("D3 GGUF tensor differs from the engine layout: " + t.name);
      t.mapped = info->data;
      by_name_.emplace(t.name, i);
    }
    readout_ = {static_cast<const float*>(Find("reax.readout.weight")->mapped),
                std::size_t{255} * 5120};
    output_norm_ = {static_cast<const float*>(Find("output_norm.weight")->mapped), 5120};
    for (const auto code : r.GetMetadataStringArray("reax.answer_codes"))
      contract_.codes.emplace_back(code);
    for (const auto id : Unsigned(r, "reax.answer_token_ids")) {
      if (id > 0xFFFFFFFFU) throw std::runtime_error("D3 answer token id out of range");
      contract_.token_ids.push_back(static_cast<std::uint32_t>(id));
    }
    contract_.temperature_bounds = Unsigned(r, "reax.temperature_bounds");
    const auto* temperatures = r.FindMetadata("reax.temperatures");
    const auto* values =
        temperatures ? std::get_if<std::vector<double>>(&temperatures->value) : nullptr;
    if (values == nullptr) throw std::runtime_error("missing D3 metadata reax.temperatures");
    contract_.temperatures = *values;
    if (contract_.codes.size() != 255 || contract_.token_ids.size() != 255)
      throw std::runtime_error("D3 artifact must carry 255 trained answer codes and ids");
  }

  std::span<const SourceTensor> Tensors() const override { return tensors_; }
  const SourceTensor* Find(std::string_view name) const override {
    const auto found = by_name_.find(name);
    return found == by_name_.end() ? nullptr : &tensors_[found->second];
  }
  std::span<const gufo::core::GgufMappedRegion> Regions() const override {
    return reader_->GetMappedRegions();
  }
  void Materialize(const SourceTensor& tensor, std::span<std::uint8_t> out) const override {
    const auto* own = Find(tensor.name);
    if (own != &tensor || out.size() != tensor.size_bytes)
      throw std::invalid_argument("D3 GGUF source: bad tensor or buffer for " + tensor.name);
    std::memcpy(out.data(), tensor.mapped, out.size());
  }
  std::span<const float> Readout() const override { return readout_; }
  std::span<const float> OutputNorm() const override { return output_norm_; }
  const DecisionContract& Contract() const override { return contract_; }
  std::unique_ptr<gufo::tokenization::QwenTokenizer> CreateTokenizer() const override {
    std::string error;
    auto tokenizer = gufo::tokenization::QwenTokenizer::CreateFromGguf(*reader_, &error);
    if (!tokenizer) throw std::runtime_error(error);
    return tokenizer;
  }
  ArtifactPrecision Precision() const override { return precision_; }
  std::string Describe() const override {
    const auto regions = reader_->GetMappedRegions();
    return "gguf " + (regions.empty() ? std::string("(memory)")
                                      : regions.front().source_path.string());
  }

 private:
  std::shared_ptr<const gufo::core::GgufReader> reader_;
  ArtifactPrecision precision_;
  std::vector<SourceTensor> tensors_;
  std::map<std::string, std::size_t, std::less<>> by_name_;
  std::span<const float> readout_, output_norm_;
  DecisionContract contract_;
};

}  // namespace

std::unique_ptr<WeightSource> OpenGgufSource(std::shared_ptr<const gufo::core::GgufReader> reader,
                                             ArtifactPrecision precision) {
  return std::make_unique<GgufSource>(std::move(reader), precision);
}

}  // namespace reax::d3
