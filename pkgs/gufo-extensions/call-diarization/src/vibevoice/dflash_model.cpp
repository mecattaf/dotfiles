#include <algorithm>
#include <set>

#include "dflash_model.hpp"

namespace gufo::models::vibevoice::dflash {
namespace {
void Expect(const json::Value& c, const char* name, std::string_view value) {
  const auto* v = c.find(name);
  if (!v || v->dump() != value)
    throw std::invalid_argument(std::string("unsupported DFlash2 ") + name);
}
void Number(const json::Value& c, const char* name, double value) {
  const auto* v = c.find(name);
  if (!v || !v->is_number() || v->as_double() != value)
    throw std::invalid_argument(std::string("unsupported DFlash2 ") + name);
}
void Id(std::uint32_t id) {
  if (id >= 152064)
    throw std::invalid_argument("DFlash2 token ID outside target vocabulary");
}
}  // namespace
void ValidateConfig(const json::Value& c) {
  Expect(c, "architectures", "[\"DFlash2DraftModel\"]");
  Expect(c, "model_type", "\"qwen3\"");
  Expect(c, "dtype", "\"bfloat16\"");
  Expect(c, "attention_bias", "false");
  Expect(c, "is_causal", "false");
  Expect(c, "tie_word_embeddings", "false");
  Expect(c, "sliding_window", "null");
  Expect(c, "hidden_act", "\"silu\"");
  Number(c, "hidden_size", kHidden);
  Number(c, "intermediate_size", kDraftIntermediate);
  Number(c, "num_hidden_layers", kDraftLayers);
  Number(c, "num_target_layers", 28);
  Number(c, "num_attention_heads", 28);
  Number(c, "num_key_value_heads", 4);
  Number(c, "head_dim", 128);
  Number(c, "vocab_size", 152064);
  Number(c, "rms_norm_eps", 1e-6);
  Number(c, "rope_theta", 1e6);
  Number(c, "max_position_embeddings", 131072);
  Expect(c, "layer_types",
         "[\"full_attention\",\"full_attention\",\"full_attention\","
         "\"full_attention\",\"full_attention\"]");
  const auto* dc = c.find("dflash_config");
  if (!dc || !dc->is_object())
    throw std::invalid_argument("missing DFlash2 architecture");
  Number(*dc, "block_size", kBlock);
  Number(*dc, "mask_token_id", kMaskToken);
  Number(*dc, "conv_kernel_size", 2);
  Number(*dc, "conv_group_size", 16);
  Number(*dc, "selector_rank", 256);
  Number(*dc, "selector_top_k", 16);
  Number(*dc, "draft_vocab_size", kDraftVocabulary);
  Expect(*dc, "target_layer_ids", "[1,7,13,19,25]");
}
void ValidateTensors(const ModelFiles& files) {
  // The published checkpoint has 82 tensors and one __metadata__ object.
  // Exact names/shapes/dtypes bind the builtin block/tap/selector protocol.
  if (files.TensorCount() != 82)
    throw std::invalid_argument("DFlash2 requires exactly82 tensors");
  const auto bf16 = [&](const std::string& name,
                        std::initializer_list<std::uint64_t> shape) {
    const auto tensor = files.Find(name);
    if (tensor.dtype != safetensors::Dtype::kBF16 ||
        !std::equal(tensor.shape.begin(), tensor.shape.end(), shape.begin(),
                    shape.end()))
      throw std::invalid_argument("unsupported DFlash2 tensor " + name);
  };
  (void)ReadVocabulary(files.Find("draft_vocab"));
  bf16("fc.weight", {kHidden, 5 * kHidden});
  bf16("hidden_norm.weight", {kHidden});
  bf16("norm.weight", {kHidden});
  bf16("candidate_selector.hidden_projection.weight", {256, kHidden});
  bf16("candidate_selector.predecessor_codebook", {152064, 256});
  bf16("candidate_selector.successor_codebook", {152064, 256});
  for (std::size_t i = 0; i < kDraftLayers; ++i) {
    const auto prefix = "layers." + std::to_string(i) + ".";
    for (const auto* name :
         {"self_attn.q_proj.weight", "self_attn.o_proj.weight"})
      bf16(prefix + name, {kHidden, kHidden});
    for (const auto* name :
         {"self_attn.k_proj.weight", "self_attn.v_proj.weight"})
      bf16(prefix + name, {512, kHidden});
    for (const auto* name : {"mlp.gate_proj.weight", "mlp.up_proj.weight"})
      bf16(prefix + name, {kDraftIntermediate, kHidden});
    bf16(prefix + "mlp.down_proj.weight", {kHidden, kDraftIntermediate});
    for (const auto* name :
         {"input_layernorm.weight", "post_attention_layernorm.weight"})
      bf16(prefix + name, {kHidden});
    for (const auto* name :
         {"self_attn.q_norm.weight", "self_attn.k_norm.weight"})
      bf16(prefix + name, {128});
    for (const auto* name : {"attention_conv.kernel_projection.weight",
                             "mlp_conv.kernel_projection.weight"})
      bf16(prefix + name, {896, kHidden});
    for (const auto* name :
         {"attention_conv.base_kernel", "mlp_conv.base_kernel"})
      bf16(prefix + name, {2, 2, kHidden});
  }
}
std::shared_ptr<ModelFiles> LoadFiles(const std::filesystem::path& path) {
  if (std::filesystem::is_regular_file(path))
    return ModelFiles::OpenSingleSafetensors(path, ValidateTensors);
  auto files = std::make_shared<ModelFiles>(path, ValidateConfig,
                                            ModelFiles::NameMapper{});
  ValidateTensors(*files);
  return files;
}
std::vector<std::uint32_t> ReadVocabulary(const TensorView& tensor) {
  if (tensor.dtype != safetensors::Dtype::kI32 ||
      tensor.shape != std::vector<std::uint64_t>{kDraftVocabulary} ||
      tensor.bytes.size() != kDraftVocabulary * 4)
    throw std::invalid_argument("unsupported DFlash2 draft_vocab tensor");
  std::vector<std::uint32_t> ids;
  std::set<std::uint32_t> seen;
  ids.reserve(kDraftVocabulary);
  for (std::size_t i = 0; i < tensor.bytes.size(); i += 4) {
    std::uint32_t id = 0;
    for (unsigned int byte = 0; byte < 4; ++byte)
      id |=
          std::uint32_t(std::to_integer<unsigned char>(tensor.bytes[i + byte]))
          << (byte * 8);
    Id(id);
    if (!seen.insert(id).second)
      throw std::invalid_argument("duplicate DFlash2 vocabulary ID");
    ids.push_back(id);
  }
  // The published offline drafter omits target EOS151643. This costs a draft
  // acceptance opportunity, never target correctness: verification and bonus
  // selection always use all152064 target rows and the target's EOS policy.
  return ids;
}
Acceptance Accept(std::span<const std::uint32_t> proposals,
                  std::span<const std::uint32_t> target,
                  std::size_t remaining_budget, std::uint32_t eos) {
  if (proposals.empty() || proposals.size() >= kBlock ||
      target.size() != proposals.size() + 1 || !remaining_budget)
    throw std::invalid_argument("invalid speculative verification/budget");
  Id(eos);
  for (auto id : proposals)
    Id(id);
  for (auto id : target)
    Id(id);
  Acceptance out;
  for (std::size_t i = 0; i < target.size(); ++i) {
    out.emitted.push_back(target[i]);
    const bool matched = i < proposals.size() && proposals[i] == target[i];
    if (matched)
      ++out.accepted_proposals;
    out.reached_eos = target[i] == eos;
    if (out.reached_eos || out.emitted.size() == remaining_budget ||
        i == proposals.size() || !matched)
      break;
  }
  out.committed_rows = out.emitted.size();
  out.incomplete = !out.reached_eos && out.emitted.size() == remaining_budget;
  return out;
}
}  // namespace gufo::models::vibevoice::dflash
