#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <limits>
#include <set>
#include <stdexcept>

#include "model_files.hpp"

namespace gufo::models::vibevoice {
namespace {
void Number(const json::Value& c, const char* key, std::size_t n) {
  const auto* v = c.find(key);
  if (!v || !v->is_number() || v->as_double() != static_cast<double>(n))
    throw std::invalid_argument(std::string("unsupported VibeVoice ") + key);
}
void Value(const json::Value& c, const char* key, std::string_view value) {
  const auto* v = c.find(key);
  if (!v || v->dump() != value)
    throw std::invalid_argument(std::string("unsupported VibeVoice ") + key);
}
const json::Value& Object(const json::Value& c, const char* key) {
  const auto* v = c.find(key);
  if (!v || !v->is_object())
    throw std::invalid_argument(std::string("missing VibeVoice ") + key);
  return *v;
}
void Encoder(const json::Value& c, std::size_t latent) {
  Value(c, "model_type", "\"vibevoice_acoustic_tokenizer_encoder\"");
  Value(c, "dtype", "\"bfloat16\"");
  Number(c, "hidden_size", latent);
  Number(c, "num_filters", 32);
  Number(c, "channels", 1);
  Number(c, "kernel_size", 7);
  Number(c, "ffn_expansion", 4);
  Value(c, "hidden_act", "\"gelu\"");
  Value(c, "depths", "[3,3,3,3,3,3,8]");
  Value(c, "downsampling_ratios", "[2,2,4,5,5,8]");
  if (c.member_double("rms_norm_eps") != 1e-5 ||
      c.member_double("vae_std") != 0.625)
    throw std::invalid_argument(
        "unsupported VibeVoice encoder precision/noise configuration");
}
}  // namespace

json::Value ReadJson(const std::filesystem::path& path) {
  std::ifstream in(path, std::ios::binary);
  if (!in)
    throw std::runtime_error("cannot open " + path.string());
  std::string text;
  std::array<char, 8192> block{};
  while (in.read(block.data(), block.size()) || in.gcount()) {
    if (text.size() + static_cast<std::size_t>(in.gcount()) > (32U << 20U))
      throw std::invalid_argument("oversized model metadata " + path.string());
    text.append(block.data(), static_cast<std::size_t>(in.gcount()));
  }
  if (in.bad())
    throw std::runtime_error("cannot read " + path.string());
  return json::parse(text);
}

void ValidateConfig(const json::Value& c) {
  Value(c, "model_type", "\"vibevoice_asr\"");
  Value(c, "architectures", "[\"VibeVoiceAsrForConditionalGeneration\"]");
  Encoder(Object(c, "acoustic_tokenizer_encoder_config"), 64);
  Encoder(Object(c, "semantic_tokenizer_encoder_config"), 128);
  Number(c, "acoustic_tokenizer_chunk_size", 1440000);
  Number(c, "audio_bos_token_id", 151646);
  Number(c, "audio_eos_token_id", 151647);
  Number(c, "audio_token_id", kAudioToken);
  const auto& t = Object(c, "text_config");
  Value(t, "model_type", "\"qwen2\"");
  Value(t, "hidden_act", "\"silu\"");
  Number(t, "hidden_size", kHidden);
  Number(t, "intermediate_size", 18944);
  Number(t, "num_hidden_layers", 28);
  Number(t, "num_attention_heads", 28);
  Number(t, "num_key_value_heads", 4);
  Number(t, "vocab_size", 152064);
  Number(t, "max_position_embeddings", 131072);
  Value(t, "tie_word_embeddings", "false");
  Value(t, "use_sliding_window", "false");
  Value(t, "use_mrope", "false");
  Value(t, "dtype", "\"bfloat16\"");
  const auto* layer_types = t.find("layer_types");
  if (!layer_types || !layer_types->is_array() || layer_types->size() != 28)
    throw std::invalid_argument("unsupported VibeVoice attention layout");
  for (const auto& type : layer_types->items())
    if (!type.is_string() || type.str() != "full_attention")
      throw std::invalid_argument("unsupported VibeVoice attention layer");
  if (t.member_double("rms_norm_eps") != 1e-6)
    throw std::invalid_argument("unsupported VibeVoice Qwen2.5 RMS/RoPE");
  const auto& rope = Object(t, "rope_parameters");
  Value(rope, "rope_type", "\"default\"");
  if (rope.member_double("rope_theta") != 1e6)
    throw std::invalid_argument("unsupported VibeVoice RoPE theta");
  if (const auto* scale = t.find("rope_scaling"); scale && !scale->is_null())
    throw std::invalid_argument("VibeVoice scaled RoPE is unsupported");
}

void ValidateGenerationConfig(const json::Value& c) {
  // im_end151645 is part of the native chat output, followed by newline and
  // the actual checkpoint EOS151643. Do not truncate the raw decoder stream.
  Number(c, "eos_token_id", kEosToken);
  Value(c, "do_sample", "false");
  Value(c, "use_cache", "true");
}

NoiseMode ParseNoiseMode(std::string_view value) {
  if (value == "sample")
    return NoiseMode::kSample;
  if (value == "mean")
    return NoiseMode::kMean;
  throw std::invalid_argument("VibeVoice noise mode must be sample or mean");
}
AttentionMode ParseAttentionMode(std::string_view value) {
  if (value == "eager")
    return AttentionMode::kEager;
  if (value == "math")
    return AttentionMode::kMath;
  if (value == "aotriton")
    return AttentionMode::kAotriton;
  throw std::invalid_argument(
      "VibeVoice attention mode must be eager, math or aotriton");
}
std::string_view AttentionModeName(AttentionMode mode) {
  switch (mode) {
    case AttentionMode::kEager:
      return "eager";
    case AttentionMode::kMath:
      return "math";
    case AttentionMode::kAotriton:
      return "aotriton";
  }
  throw std::invalid_argument("invalid VibeVoice attention mode");
}

bool Probe(std::string_view path) {
  try {
    ValidateConfig(ReadJson(std::filesystem::path(path) / "config.json"));
    ValidateGenerationConfig(
        ReadJson(std::filesystem::path(path) / "generation_config.json"));
    return true;
  } catch (const std::exception&) {
    return false;
  }
}

ModelFiles::ModelFiles(std::filesystem::path path)
    : ModelFiles(path,
                 [directory = path](const json::Value& config) {
                   ValidateConfig(config);
                   ValidateGenerationConfig(
                       ReadJson(directory / "generation_config.json"));
                 },
                 {}) {}
ModelFiles::ModelFiles(std::filesystem::path path, ConfigValidator validator,
                       NameMapper mapper)
    : directory_(std::move(path)), name_mapper_(std::move(mapper)) {
  if (!validator)
    throw std::invalid_argument(
        "model variant requires strict config validation");
  validator(ReadJson(directory_ / "config.json"));
  std::set<std::string> files;
  const auto index = directory_ / "model.safetensors.index.json";
  if (std::filesystem::exists(index)) {
    const auto metadata = ReadJson(index);
    const auto& map = Object(metadata, "weight_map");
    for (const auto& [name, value] : map.members()) {
      if (!value.is_string())
        throw std::invalid_argument("invalid shard for " + name);
      const std::filesystem::path relative(value.str());
      if (relative.has_parent_path() || relative.extension() != ".safetensors")
        throw std::invalid_argument("invalid safetensors shard path");
      files.insert(value.str());
    }
  } else
    files.insert("model.safetensors");
  if (files.empty())
    throw std::invalid_argument("empty safetensors index");
  for (const auto& name : files)
    AddShard(directory_ / name);
}
ModelFiles::ModelFiles(const std::filesystem::path& file, SingleFileTag)
    : directory_(file.parent_path()) {
  if (file.extension() != ".safetensors" ||
      !std::filesystem::is_regular_file(file))
    throw std::invalid_argument("component must be one safetensors file");
  AddShard(file);
}
std::shared_ptr<ModelFiles> ModelFiles::OpenSingleSafetensors(
    const std::filesystem::path& file,
    const std::function<void(const ModelFiles&)>& validator) {
  if (!validator)
    throw std::invalid_argument("component requires strict tensor validation");
  auto model =
      std::shared_ptr<ModelFiles>(new ModelFiles(file, SingleFileTag{}));
  validator(*model);
  return model;
}
void ModelFiles::AddShard(const std::filesystem::path& file) {
  std::string error;
  Shard shard;
  shard.mapping = platform::ReadOnlyMappedFile::Open(file, &error);
  if (!shard.mapping.valid())
    throw std::runtime_error("cannot map " + file.string() + ": " + error);
  shard.header = safetensors::Parse(
      std::as_bytes(std::span(shard.mapping.data(), shard.mapping.size())));
  const auto si = shards_.size();
  for (std::size_t i = 0; i < shard.header.tensors.size(); ++i)
    if (!tensors_.emplace(shard.header.tensors[i].name, Location{si, i}).second)
      throw std::invalid_argument("duplicate model tensor");
  shards_.push_back(std::move(shard));
}
TensorView ModelFiles::Find(std::string_view name) const {
  const auto actual = name_mapper_ ? name_mapper_(name) : std::string(name);
  const auto it = tensors_.find(actual);
  if (it == tensors_.end())
    throw std::invalid_argument("missing model tensor " + std::string(name));
  const auto& shard = shards_.at(it->second.shard);
  const auto& t = shard.header.tensors.at(it->second.tensor);
  return {t.dtype, t.shape,
          std::as_bytes(std::span(
              shard.mapping.data() + shard.header.payload_offset + t.begin,
              static_cast<std::size_t>(t.end - t.begin)))};
}
bool ModelFiles::Contains(std::string_view name) const {
  return tensors_.contains(name_mapper_ ? name_mapper_(name)
                                        : std::string(name));
}

std::vector<float> NormalizeWaveform(std::span<const float> audio) {
  if (audio.empty() || audio.size() > 3600ULL * kRate)
    throw std::invalid_argument(
        "VibeVoice audio must be nonempty and at most one hour");
  double power = 0;
  for (float v : audio) {
    if (!std::isfinite(v))
      throw std::invalid_argument("non-finite waveform");
    power += static_cast<double>(v) * v;
  }
  const float rms = static_cast<float>(std::sqrt(power / audio.size()));
  const float scale =
      static_cast<float>(std::pow(10.0, -25.0 / 20.0)) / (rms + 1e-6F);
  std::vector<float> out(((audio.size() + kHop - 1) / kHop) * kHop);
  float peak = 0;
  for (std::size_t i = 0; i < audio.size(); ++i) {
    out[i] = audio[i] * scale;
    peak = std::max(peak, std::abs(out[i]));
  }
  if (peak > 1.0F)
    for (std::size_t i = 0; i < audio.size(); ++i)
      out[i] /= peak + 1e-6F;
  return out;
}
}  // namespace gufo::models::vibevoice
