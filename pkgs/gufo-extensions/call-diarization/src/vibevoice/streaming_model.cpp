#include "streaming_model.hpp"

#include <array>
#include <charconv>
#include <stdexcept>

namespace gufo::models::vibevoice {
namespace {
void Expected(const json::Value& value, const char* key, std::string_view expected) {
  const auto* found = value.find(key);
  if (!found || found->dump() != expected)
    throw std::invalid_argument(std::string("unsupported streaming VibeVoice ") + key);
}
const json::Value& Object(const json::Value& value, const char* key) {
  const auto* found = value.find(key);
  if (!found || !found->is_object())
    throw std::invalid_argument(std::string("missing streaming VibeVoice ") + key);
  return *found;
}
void Encoder(const json::Value& c, bool acoustic) {
  Expected(c, "model_type", acoustic ? "\"vibevoice_acoustic_tokenizer\""
                                     : "\"vibevoice_semantic_tokenizer\"");
  Expected(c, "dtype", "\"bfloat16\"");
  Expected(c, "causal", "true");
  Expected(c, "channels", "1");
  Expected(c, "encoder_n_filters", "32");
  Expected(c, "encoder_depths", "\"3-3-3-3-3-3-8\"");
  Expected(c, "encoder_ratios", "[8,5,5,4,2,2]");
  Expected(c, "conv_bias", "true");
  Expected(c, "conv_norm", "\"none\"");
  Expected(c, "pad_mode", "\"constant\"");
  Expected(c, "disable_last_norm", "true");
  Expected(c, "layernorm", "\"RMSNorm\"");
  Expected(c, "layernorm_elementwise_affine", "true");
  Expected(c, "mixer_layer", "\"depthwise_conv\"");
  Expected(c, "std_dist_type", acoustic ? "\"gaussian\"" : "\"none\"");
  if (c.member_double("layernorm_eps") != 1e-5 ||
      c.member_double("fix_std") != (acoustic ? 0.5 : 0.0))
    throw std::invalid_argument("unsupported streaming VibeVoice norm/noise");
}
std::pair<std::size_t, std::string_view> Index(std::string_view input) {
  const auto dot = input.find('.');
  if (dot == std::string_view::npos)
    throw std::invalid_argument("invalid streaming tensor stage");
  std::size_t value = 0;
  const auto [end, status] = std::from_chars(input.data(), input.data() + dot, value);
  if (status != std::errc{} || end != input.data() + dot)
    throw std::invalid_argument("invalid streaming tensor stage");
  return {value, input.substr(dot + 1)};
}
std::string Block(std::string_view suffix) {
  const auto [index, tail] = Index(suffix);
  if (index >= 8)
    throw std::invalid_argument("streaming encoder block outside checkpoint");
  return std::to_string(index) + "." +
         (tail.starts_with("mixer.conv.")
              ? "mixer.conv.conv.conv." + std::string(tail.substr(11))
              : std::string(tail));
}
}  // namespace

void ValidateStreamingConfig(const json::Value& c) {
  Expected(c, "model_type", "\"vibevoice\"");
  Expected(c, "architectures", "[\"VibeVoiceForASRStreamingTraining\"]");
  Expected(c, "use_semantic_feature", "true");
  Expected(c, "target_sample_rate", "24000");
  Expected(c, "speech_tok_compress_ratio", "3200");
  Expected(c, "acoustic_vae_dim", "64");
  Expected(c, "semantic_vae_dim", "128");
  Encoder(Object(c, "acoustic_tokenizer_config"), true);
  Encoder(Object(c, "semantic_tokenizer_config"), false);
  const auto& d = Object(c, "decoder_config");
  for (const auto& [key, value] : std::array<std::pair<const char*, const char*>, 12>{
           {{"model_type", "\"qwen2\""}, {"dtype", "\"bfloat16\""},
            {"hidden_size", "3584"}, {"intermediate_size", "18944"},
            {"num_hidden_layers", "28"}, {"num_attention_heads", "28"},
            {"num_key_value_heads", "4"}, {"vocab_size", "152064"},
            {"max_position_embeddings", "131072"}, {"hidden_act", "\"silu\""},
            {"use_mrope", "false"}, {"use_sliding_window", "false"}}})
    Expected(d, key, value);
  if (d.member_double("rms_norm_eps") != 1e-6 || d.member_double("rope_theta") != 1e6)
    throw std::invalid_argument("unsupported streaming VibeVoice decoder norm/RoPE");
  const auto* layers = d.find("layer_types");
  if (!layers || !layers->is_array() || layers->size() != 28)
    throw std::invalid_argument("unsupported streaming VibeVoice attention layout");
  for (const auto& layer : layers->items())
    if (!layer.is_string() || layer.str() != "full_attention")
      throw std::invalid_argument("unsupported streaming VibeVoice attention layer");
  if (const auto* rope = d.find("rope_scaling"); rope && !rope->is_null())
    throw std::invalid_argument("scaled streaming VibeVoice RoPE is unsupported");
}

void ValidateStreamingProcessor(const json::Value& c) {
  Expected(c, "speech_tok_compress_ratio", "3200");
  Expected(c, "target_sample_rate", "24000");
  Expected(c, "normalize_audio", "false");
  Expected(c, "chunk_frames", "22");
  Expected(c, "lookahead_frames", "4");
}

std::string StreamingTensorName(std::string_view name) {
  if (name.starts_with("language_model.model."))
    return "model.language_model." + std::string(name.substr(21));
  if (name == "language_model.lm_head.weight")
    return "lm_head.weight";
  for (std::string_view type : {"acoustic", "semantic"}) {
    const auto source = std::string(type) + "_tokenizer_encoder.";
    const auto target = "model." + std::string(type) + "_tokenizer.encoder.";
    if (name.starts_with(source)) {
      const auto rest = name.substr(source.size());
      if (rest.starts_with("stem.conv.conv."))
        return target + "downsample_layers.0.0.conv.conv." + std::string(rest.substr(15));
      if (rest.starts_with("head.conv."))
        return target + "head.conv.conv." + std::string(rest.substr(10));
      if (rest.starts_with("stem.stage."))
        return target + "stages.0." + Block(rest.substr(11));
      if (rest.starts_with("conv_layers.")) {
        const auto [index, tail] = Index(rest.substr(12));
        if (index >= 6)
          throw std::invalid_argument("streaming encoder stage outside checkpoint");
        if (tail.starts_with("conv.conv."))
          return target + "downsample_layers." + std::to_string(index + 1) +
                 ".0.conv.conv." + std::string(tail.substr(10));
        if (tail.starts_with("stage."))
          return target + "stages." + std::to_string(index + 1) + "." + Block(tail.substr(6));
      }
      throw std::invalid_argument("unsupported streaming encoder tensor " + std::string(name));
    }
    const auto connector = "multi_modal_projector." + std::string(type);
    if (name.starts_with(connector + "_linear_1."))
      return "model." + std::string(type) + "_connector.fc1." + std::string(name.substr(connector.size() + 10));
    if (name.starts_with(connector + "_linear_2."))
      return "model." + std::string(type) + "_connector.fc2." + std::string(name.substr(connector.size() + 10));
    if (name.starts_with(connector + "_norm."))
      return "model." + std::string(type) + "_connector.norm." + std::string(name.substr(connector.size() + 6));
  }
  throw std::invalid_argument("unsupported streaming tensor " + std::string(name));
}

std::string StreamingPrompt(std::string_view context) {
  if (context.size() > 16384 || context.find('\0') != std::string_view::npos)
    throw std::invalid_argument("invalid streaming VibeVoice context");
  std::string prompt =
      "You are a helpful assistant that transcribes audio input into text output. "
      "Please transcribe the following audios streamingly with these keys: speaker, content";
  if (!context.empty())
    prompt += " and extra info: " + std::string(context);
  return prompt + '\n';
}
}  // namespace gufo::models::vibevoice
