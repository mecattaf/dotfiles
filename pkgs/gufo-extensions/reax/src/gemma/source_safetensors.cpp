// SPDX-License-Identifier: Apache-2.0
// Release route: a Gemma member straight from its official part directory.
//
// Utopia reproduces tools/convert_gemma_gufo.py (llama.cpp conversion/gemma.py
// Gemma4Model at 1579b025, BF16 output) followed by llama-quantize Q8_0
// (--token-embedding-type bf16, readout F32), tensor by tensor:
//   language_model.embed_tokens.weight  -> token_embd.weight   BF16, verbatim
//   language_model.norm.weight           -> output_norm.weight  F32 (exact widening)
//   layers.L.input_layernorm             -> blk.L.attn_norm      F32
//   layers.L.self_attn.{q,k,v,o}_proj    -> blk.L.attn_{q,k,v,output}  Q8_0
//   layers.L.self_attn.{q,k}_norm        -> blk.L.attn_{q,k}_norm      F32
//   layers.L.post_attention_layernorm    -> blk.L.post_attention_norm  F32
//   layers.L.pre_feedforward_layernorm   -> blk.L.ffn_norm             F32
//   layers.L.mlp.{gate,up,down}_proj     -> blk.L.ffn_{gate,up,down}   Q8_0
//   layers.L.post_feedforward_layernorm  -> blk.L.post_ffw_norm        F32
//   layers.L.layer_scalar                -> blk.L.layer_output_scale   F32
//   rope_freqs.weight: 64 ones then 192 x 1e30 (proportional RoPE, 0.25)
//   readout.safetensors weight           -> reax.readout.weight F32 (pinned)
// Gemma 4 norms are stored unshifted (Gemma4Model.norm_shift is 0), and the
// embedding keeps all 262,144 rows (the converter's vocabulary count is not
// smaller). The 410 projections are quantized at load by
// reax::common::QuantizeQ8RowsFromBf16, which equals ggml's reference.
//
// Karpo maps the same names, except that each projection is the
// compressed-tensors NVFP4 group (weight_packed, weight_scale,
// weight_global_scale, input_global_scale), passed through verbatim into the
// nv_ fields of TensorRef.
#include <algorithm>
#include <bit>
#include <cmath>
#include <cstring>
#include <deque>
#include <fstream>
#include <gufo/ext/crypto.hpp>
#include <gufo/ext/platform/mapped_file.hpp>
#include <gufo/ext/platform/pages.hpp>
#include <iterator>
#include <mutex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <thread>
#include <utility>
#include <vector>

#include "common/q8_quantize.hpp"
#include "common/safetensors_files.hpp"
#include "source.hpp"
#include "tokenizer_json.hpp"

namespace reax::gemma {
namespace {

namespace st = gufo::safetensors;
using ::gufo::core::GgmlType;
using native_donor::TensorRef;

constexpr std::string_view kReadoutSha256 =
    "ccb630d849aed395b9a61cf72cd375cf6f91ccd133998df691cc7185aa82b90a";
constexpr std::uint64_t kLayers = 60;
constexpr std::uint64_t kHidden = 5376;
constexpr std::uint64_t kFfn = 21504;
constexpr std::uint64_t kHeads = 32;
constexpr std::uint64_t kVocab = 262144;
constexpr std::uint64_t kSlidingHeadDim = 256;
constexpr std::uint64_t kGlobalHeadDim = 512;
constexpr std::uint64_t kSlidingKvHeads = 16;
constexpr std::uint64_t kGlobalKvHeads = 4;
constexpr std::uint64_t kRotatedPairs = 64;  // 512 * 0.25 / 2
constexpr std::size_t kSmallJson = std::size_t{4} << 20U;
constexpr std::size_t kBf16BlockBytes = 64;  // 32 BF16 values
constexpr std::size_t kQ8BlockBytes = 34;

[[noreturn]] void Fail(const std::string& message) {
  throw std::runtime_error("reax Gemma part: " + message);
}

bool IsGlobal(std::uint64_t layer) { return layer % 6 == 5; }

// ---- config.json, decision_config.json, recipe.yaml ------------------------

// A pointer, not a reference, so call sites may pass temporary strings.
const Value* Member(const Value& object, const char* name, const std::string& where) {
  const auto* value = object.is_object() ? object.find(name) : nullptr;
  if (value == nullptr) {
    Fail(where + " has no " + name);
  }
  return value;
}

void RequireNumber(const Value& object, const char* name, double expected,
                   const std::string& where) {
  const auto& value = *Member(object, name, where);
  if (!value.is_number() || value.as_double() != expected) {
    Fail(where + "." + name + " is " + value.dump() + ", expected " +
         Value(expected).dump());
  }
}

void RequireString(const Value& object, const char* name, std::string_view expected,
                   const std::string& where) {
  const auto& value = *Member(object, name, where);
  if (!value.is_string() || value.str() != expected) {
    Fail(where + "." + name + " is " + value.dump() + ", expected \"" +
         std::string(expected) + "\"");
  }
}

void RequireBool(const Value& object, const char* name, bool expected,
                 const std::string& where) {
  const auto& value = *Member(object, name, where);
  if (!value.is_bool() || value.as_bool() != expected) {
    Fail(where + "." + name + " is " + value.dump() + ", expected " +
         (expected ? "true" : "false"));
  }
}

void RequireNullOrAbsent(const Value& object, const char* name, const std::string& where) {
  const auto* value = object.find(name);
  if (value != nullptr && !value->is_null()) {
    Fail(where + "." + name + " is " + value->dump() + ", expected null");
  }
}

// Every value convert_gemma_gufo.py validate_metadata pins, plus the ones
// the converter and the donor rely on (RoPE, epsilon, activation, ties).
native_donor::Config ConfigFromJson(const Value& config) {
  const std::string top = "config.json";
  RequireString(config, "model_type", "gemma4", top);
  const auto& t = *Member(config, "text_config", top);
  const std::string where = "config.json text_config";
  RequireString(t, "model_type", "gemma4_text", where);
  RequireNumber(t, "hidden_size", kHidden, where);
  RequireNumber(t, "intermediate_size", kFfn, where);
  RequireNumber(t, "num_hidden_layers", kLayers, where);
  RequireNumber(t, "num_attention_heads", kHeads, where);
  RequireNumber(t, "num_key_value_heads", kSlidingKvHeads, where);
  RequireNumber(t, "head_dim", kSlidingHeadDim, where);
  RequireNumber(t, "sliding_window", 1024, where);
  RequireBool(t, "attention_k_eq_v", true, where);
  RequireNumber(t, "num_kv_shared_layers", 0, where);
  RequireNumber(t, "hidden_size_per_layer_input", 0, where);
  RequireBool(t, "enable_moe_block", false, where);
  RequireNumber(t, "final_logit_softcapping", 30.0, where);
  RequireNumber(t, "rms_norm_eps", 1e-6, where);
  RequireNumber(t, "vocab_size", kVocab, where);
  RequireNumber(t, "max_position_embeddings", 262144, where);
  RequireString(t, "hidden_activation", "gelu_pytorch_tanh", where);
  RequireBool(t, "attention_bias", false, where);
  RequireBool(t, "tie_word_embeddings", true, where);
  RequireNullOrAbsent(t, "num_experts", where);
  const auto* wide = t.find("use_double_wide_mlp");
  if (wide != nullptr && !(wide->is_bool() && !wide->as_bool())) {
    Fail(where + ".use_double_wide_mlp must be false");
  }
  const auto& types = *Member(t, "layer_types", where);
  if (!types.is_array() || types.size() != kLayers) {
    Fail(where + ".layer_types must list 60 layers");
  }
  for (std::uint64_t l = 0; l < kLayers; ++l) {
    const auto& type = types.items()[l];
    const char* expected = IsGlobal(l) ? "full_attention" : "sliding_attention";
    if (!type.is_string() || type.str() != expected) {
      Fail(where + ".layer_types is not five sliding layers then one full layer");
    }
  }
  const auto& per_layer = *Member(t, "per_layer_config", where);
  if (!per_layer.is_object() || per_layer.size() != kLayers / 6) {
    Fail(where + ".per_layer_config must describe the 10 full-attention layers");
  }
  for (std::uint64_t l = 5; l < kLayers; l += 6) {
    char key[3] = {static_cast<char>('0' + l / 10), static_cast<char>('0' + l % 10), 0};
    const auto& layer = *Member(per_layer, key, where + ".per_layer_config");
    const std::string at = where + ".per_layer_config." + key;
    RequireNumber(layer, "head_dim", kGlobalHeadDim, at);
    RequireNumber(layer, "num_key_value_heads", kGlobalKvHeads, at);
    if (layer.size() != 2) {
      Fail(at + " has unexpected fields");
    }
  }
  const auto& rope = *Member(t, "rope_parameters", where);
  const auto& full = *Member(rope, "full_attention", where + ".rope_parameters");
  RequireString(full, "rope_type", "proportional", where + ".rope_parameters.full_attention");
  RequireNumber(full, "partial_rotary_factor", 0.25, where + ".rope_parameters.full_attention");
  RequireNumber(full, "rope_theta", 1000000.0, where + ".rope_parameters.full_attention");
  const auto& sliding = *Member(rope, "sliding_attention", where + ".rope_parameters");
  RequireString(sliding, "rope_type", "default", where + ".rope_parameters.sliding_attention");
  RequireNumber(sliding, "rope_theta", 10000.0, where + ".rope_parameters.sliding_attention");
  const auto* partial = sliding.find("partial_rotary_factor");
  if (partial != nullptr && !(partial->is_number() && partial->as_double() == 1.0)) {
    Fail(where + ".rope_parameters.sliding_attention.partial_rotary_factor must be 1");
  }

  native_donor::Config c;
  c.num_layers = kLayers;
  c.hidden_size = kHidden;
  c.ffn_size = kFfn;
  c.context_length = 262144;
  c.rms_eps = static_cast<float>(1e-6);
  c.num_heads = kHeads;
  for (std::uint64_t l = 0; l < kLayers; ++l) {
    c.kv_heads.push_back(IsGlobal(l) ? kGlobalKvHeads : kSlidingKvHeads);
    c.sliding.push_back(IsGlobal(l) ? 0 : 1);
  }
  c.head_dim_global = kGlobalHeadDim;
  c.head_dim_sliding = kSlidingHeadDim;
  c.rope_dim_global = kGlobalHeadDim;  // pairs past kRotatedPairs carry 1e30
  c.rope_dim_sliding = kSlidingHeadDim;
  c.rope_theta_global = 1000000.0F;
  c.rope_theta_sliding = 10000.0F;
  c.sliding_window = 1024;
  c.final_logit_softcap = 30.0F;
  return c;
}

// compressed-tensors NVFP4 W4A4 with 16-element groups, E4M3FN scales: the
// only scheme the packed Karpo path implements.
void CheckNvfp4Scheme(const Value& config, const std::filesystem::path& recipe_path) {
  const std::string where = "config.json quantization_config";
  const auto& q = *Member(config, "quantization_config", "config.json");
  RequireString(q, "quant_method", "compressed-tensors", where);
  RequireString(q, "format", "nvfp4-pack-quantized", where);
  RequireString(q, "quantization_status", "compressed", where);
  RequireNullOrAbsent(q, "kv_cache_scheme", where);
  const auto& groups = *Member(q, "config_groups", where);
  if (!groups.is_object() || groups.size() != 1) {
    Fail(where + ".config_groups must hold exactly one group");
  }
  const auto& group = groups.members().front().second;
  const std::string g = where + ".config_groups." + groups.members().front().first;
  RequireString(group, "format", "nvfp4-pack-quantized", g);
  RequireNullOrAbsent(group, "output_activations", g);
  const auto& targets = *Member(group, "targets", g);
  if (!targets.is_array() || targets.size() != 1 || targets.items()[0].str() != "Linear") {
    Fail(g + ".targets must be [\"Linear\"]");
  }
  for (const char* side : {"weights", "input_activations"}) {
    const auto& s = *Member(group, side, g);
    const std::string at = g + "." + side;
    RequireNumber(s, "num_bits", 4, at);
    RequireString(s, "type", "float", at);
    RequireNumber(s, "group_size", 16, at);
    RequireString(s, "strategy", "tensor_group", at);
    RequireBool(s, "symmetric", true, at);
    RequireString(s, "scale_dtype", "torch.float8_e4m3fn", at);
    RequireNullOrAbsent(s, "block_structure", at);
    RequireNullOrAbsent(s, "actorder", at);
  }
  RequireBool(*Member(group, "weights", g), "dynamic", false, g + ".weights");
  RequireString(*Member(group, "input_activations", g), "dynamic", "local",
                g + ".input_activations");
  // Nothing of the text model may be left unquantized.
  const auto& ignore = *Member(q, "ignore", where);
  if (!ignore.is_array()) {
    Fail(where + ".ignore is not an array");
  }
  for (const auto& entry : ignore.items()) {
    const auto& name = entry.str();
    if (!entry.is_string() ||
        (name != "lm_head" && name.find("vision") == std::string::npos &&
         name.find("audio") == std::string::npos)) {
      Fail(where + ".ignore names a text-model module: " + entry.dump());
    }
  }
  // recipe.yaml: the llm-compressor recipe must name the NVFP4 scheme, once.
  std::ifstream input(recipe_path);
  if (!input) {
    Fail("cannot read " + recipe_path.string());
  }
  std::string line;
  int schemes = 0;
  std::size_t bytes = 0;
  while (std::getline(input, line)) {
    bytes += line.size() + 1;
    if (bytes > 65536) {
      Fail(recipe_path.string() + " is too large for a quantization recipe");
    }
    const auto begin = line.find_first_not_of(" \t");
    if (begin == std::string::npos || line.compare(begin, 7, "scheme:") != 0) {
      continue;
    }
    auto value = line.substr(begin + 7);
    value.erase(0, value.find_first_not_of(" \t"));
    value.erase(value.find_last_not_of(" \t\r") + 1);
    if (value != "NVFP4") {
      Fail(recipe_path.string() + " names scheme \"" + value + "\", expected NVFP4");
    }
    ++schemes;
  }
  if (schemes != 1) {
    Fail(recipe_path.string() + " must name exactly one NVFP4 scheme");
  }
}

// What convert_gemma_gufo.py validate_metadata pins in decision_config.json.
void CheckDecisionConfig(const Value& d) {
  const std::string where = "decision_config.json";
  RequireString(d, "template", "karpo-blocks-v1", where);
  RequireString(d, "attention", "bidirectional", where);
  RequireString(d, "readout_dtype", "float32", where);
  RequireString(d, "marker", "<mask>", where);
  const auto& temperatures = *Member(d, "temperatures", where);
  if (!temperatures.is_object() || temperatures.size() != 3) {
    Fail(where + ".temperatures must be {choice, noul, score}");
  }
  for (const char* type : {"choice", "noul", "score"}) {
    RequireNumber(temperatures, type, 1.0, where + ".temperatures");
  }
  const auto& codes = *Member(d, "codes", where);
  const auto& ids = *Member(d, "token_ids", where);
  if (!codes.is_array() || !ids.is_array() || codes.size() != 255 || ids.size() != 255) {
    Fail(where + " must carry 255 codes and token ids");
  }
}

// ---- Tensors ----------------------------------------------------------------

struct Derived {
  enum class Kind : std::uint8_t { kQ8FromBf16, kF32FromBf16 };
  Kind kind;
  const common::SafetensorsTensor* source;
};

// BF16 [rows][cols] -> Q8_0 rows, `threads` workers over page-aligned chunks
// of the mapping; each chunk's pages are dropped from this process after its
// blocks are quantized (gufo::platform::VisitMappedChunks). A 32-value block
// that straddles two chunks is quantized afterwards from the mapping.
void QuantizeMapped(const std::uint8_t* source, std::size_t bytes, std::uint8_t* out,
                    std::size_t threads) {
  const std::size_t blocks = bytes / kBf16BlockBytes;
  const auto quantize = [&](std::size_t first, std::size_t last) {
    if (last > first) {
      common::QuantizeQ8RowsFromBf16(
          reinterpret_cast<const std::uint16_t*>(source + first * kBf16BlockBytes),
          (last - first) * 32, out + first * kQ8BlockBytes);
    }
  };
  if (!gufo::platform::CanVisitMappedChunks()) {
    std::vector<std::jthread> workers;
    const std::size_t count = std::max<std::size_t>(1, std::min(threads, blocks));
    for (std::size_t w = 0; w < count; ++w) {
      workers.emplace_back([&, w] { quantize(blocks * w / count, blocks * (w + 1) / count); });
    }
    return;
  }
  const std::size_t page = gufo::platform::SystemPageSize();
  const auto address = reinterpret_cast<std::uintptr_t>(source);
  const std::uintptr_t aligned = address / page * page;
  const std::size_t lead = address - aligned;
  // 8 MiB chunks: a 21504 x 5376 projection splits into 28 of them.
  const std::size_t chunk = std::max<std::size_t>(page, (std::size_t{8} << 20U) / page * page);
  std::mutex mutex;
  std::vector<std::size_t> straddling;
  gufo::platform::VisitMappedChunks(
      reinterpret_cast<const void*>(aligned), lead + bytes, chunk, threads,
      [&](std::size_t, std::size_t offset, const void*, std::size_t size) {
        // Tensor-relative byte range of this chunk.
        const std::size_t begin = offset > lead ? offset - lead : 0;
        const std::size_t end = std::min(offset + size > lead ? offset + size - lead : 0, bytes);
        if (end <= begin) {
          return true;
        }
        quantize((begin + kBf16BlockBytes - 1) / kBf16BlockBytes, end / kBf16BlockBytes);
        if (end % kBf16BlockBytes != 0 && end < bytes) {
          std::lock_guard lock(mutex);
          straddling.push_back(end / kBf16BlockBytes);
        }
        return true;
      });
  for (const auto block : straddling) {
    quantize(block, block + 1);
  }
}

class PartSource final : public WeightSource {
 public:
  PartSource(std::filesystem::path directory, GemmaPart part, PartOptions options)
      : directory_(std::move(directory)),
        part_(part),
        threads_(options.threads != 0
                     ? options.threads
                     : std::max<std::size_t>(1, std::thread::hardware_concurrency())),
        model_(common::SafetensorsFiles::FromIndex(directory_)),
        head_(directory_, {"readout.safetensors"}) {
    const auto config = common::ReadJsonFile(directory_ / "config.json", kSmallJson);
    const bool packed = part_ == GemmaPart::kKarpo;
    if (packed) {
      CheckNvfp4Scheme(config, directory_ / "recipe.yaml");
    } else {
      RequireNullOrAbsent(config, "quantization_config", "config.json");
    }
    weights_.config = ConfigFromJson(config);
    ValidateReleasedGeometry(weights_.config);
    decision_ = common::ReadJsonFile(directory_ / "decision_config.json", kSmallJson);
    CheckDecisionConfig(decision_);
    BindReadout();
    regions_ = model_.MappedRegions();
    prefix_ = packed ? "model.language_model." : "language_model.";
    Bind();
  }

  const native_donor::ModelWeights& Weights() const override { return weights_; }
  std::span<const float> Readout() const override { return readout_; }
  std::span<const ::gufo::core::GgufMappedRegion> Regions() const override {
    return regions_;
  }

  void Materialize(const TensorRef& tensor, std::span<std::uint8_t> out) const override {
    if (tensor.empty() || out.size() != tensor.SizeBytes()) {
      throw std::invalid_argument("reax Gemma part: buffer for " + std::string(tensor.name) +
                                  " must hold " + std::to_string(tensor.SizeBytes()) +
                                  " bytes");
    }
    if (!IsDerived(tensor)) {
      const auto shard = tensor.shard;
      if (shard >= regions_.size() ||
          tensor.data != static_cast<const std::uint8_t*>(regions_[shard].data) +
                             tensor.file_offset) {
        throw std::invalid_argument("reax Gemma part: " + std::string(tensor.name) +
                                    " does not belong to this source");
      }
      std::memcpy(out.data(), tensor.data, out.size());
      return;
    }
    if (tensor.file_offset >= derived_.size() || tensor.data != &derived_[tensor.file_offset]) {
      throw std::invalid_argument("reax Gemma part: " + std::string(tensor.name) +
                                  " is not a tensor this source derives");
    }
    const auto& derived = derived_[tensor.file_offset];
    const auto* source = reinterpret_cast<const std::uint8_t*>(derived.source->bytes.data());
    const std::size_t bytes = derived.source->bytes.size();
    switch (derived.kind) {
      case Derived::Kind::kQ8FromBf16:
        QuantizeMapped(source, bytes, out.data(), threads_);
        return;
      case Derived::Kind::kF32FromBf16:
        for (std::size_t i = 0; i < bytes / 2; ++i) {
          std::uint16_t bits = 0;
          std::memcpy(&bits, source + 2 * i, sizeof(bits));
          const float value = common::Bf16ToFloat(bits);
          std::memcpy(out.data() + 4 * i, &value, sizeof(value));
        }
        return;
    }
  }

  std::unique_ptr<native_donor::Tokenizer> CreateTokenizer() const override {
    return CreateTokenizerFromPart(directory_);
  }

  void ValidateDecisionConfig(const Value& config) const override {
    // The trained head's row order is the part's own decision_config.json
    // (the converter copies codes and token_ids from it into the GGUF).
    const auto* codes = config.is_object() ? config.find("codes") : nullptr;
    const auto* ids = config.is_object() ? config.find("token_ids") : nullptr;
    if (codes == nullptr || ids == nullptr || config.member_str("marker") != "<mask>" ||
        codes->dump() != decision_.find("codes")->dump() ||
        ids->dump() != decision_.find("token_ids")->dump()) {
      throw std::invalid_argument(
          "Gemma sidecar code order differs from the part's trained head row order");
    }
  }

  void ValidatePrecision(ArtifactPrecision precision) const override {
    const auto provided = part_ == GemmaPart::kUtopia ? ArtifactPrecision::kQ8Candidate
                                                      : ArtifactPrecision::kReference16;
    if (precision != provided) {
      throw std::runtime_error(
          std::string("the release route loads ") + PartName(part_) +
          (part_ == GemmaPart::kUtopia ? " as Q8_0 (quantized at load)"
                                       : " as its released NVFP4 weights") +
          "; another precision needs a converted GGUF");
    }
  }

  std::string Describe() const override { return "part " + directory_.string(); }

 private:
  void BindReadout() {
    if (head_.Tensors().size() != 1) {
      Fail("readout.safetensors must hold exactly one tensor");
    }
    const auto& weight = head_.Require("weight", st::Dtype::kF32, {255, kHidden});
    if (reinterpret_cast<std::uintptr_t>(weight.bytes.data()) % alignof(float) != 0) {
      Fail("readout.safetensors weight is not 4-byte aligned");
    }
    if (gufo::crypto::Sha256FileHex(directory_ / "readout.safetensors") != kReadoutSha256) {
      Fail("readout.safetensors differs from the pinned release bytes");
    }
    readout_ = {reinterpret_cast<const float*>(weight.bytes.data()), 255 * kHidden};
  }

  std::string_view Store(std::string name) {
    names_.push_back(std::move(name));
    return names_.back();
  }

  const common::SafetensorsTensor& Source(const std::string& suffix, st::Dtype dtype,
                                          std::initializer_list<std::uint64_t> shape) {
    const auto name = prefix_ + suffix;
    const auto& tensor = model_.Require(name, dtype, shape);
    if (!consumed_.insert(std::string(tensor.name)).second) {
      Fail("tensor " + name + " is bound twice");
    }
    return tensor;
  }

  TensorRef Addressed(const common::SafetensorsTensor& source, std::string gguf_name,
                      GgmlType type, std::uint64_t cols, std::uint64_t rows) {
    TensorRef t;
    t.data = source.bytes.data();
    t.type = type;
    t.cols = cols;
    t.rows = rows;
    t.shard = source.shard;
    t.file_offset = source.file_offset;
    t.name = Store(std::move(gguf_name));
    return t;
  }

  TensorRef Derive(Derived::Kind kind, const common::SafetensorsTensor& source,
                   std::string gguf_name, GgmlType type, std::uint64_t cols,
                   std::uint64_t rows) {
    if (reinterpret_cast<std::uintptr_t>(source.bytes.data()) % 2 != 0) {
      Fail("tensor " + std::string(source.name) + " is not 2-byte aligned");
    }
    derived_.push_back({kind, &source});
    TensorRef t;
    t.data = &derived_.back();
    t.type = type;
    t.cols = cols;
    t.rows = rows;
    t.shard = kDerivedShard;
    t.file_offset = derived_.size() - 1;
    t.name = Store(std::move(gguf_name));
    return t;
  }

  // An RMSNorm weight vector: BF16 [width] -> F32, unshifted.
  TensorRef Norm(const std::string& suffix, std::string gguf_name, std::uint64_t width) {
    return Derive(Derived::Kind::kF32FromBf16, Source(suffix, st::Dtype::kBF16, {width}),
                  std::move(gguf_name), GgmlType::kF32, width, 1);
  }

  // A dense projection [rows outputs][cols inputs]: Q8_0 from BF16 (Utopia)
  // or the packed NVFP4 group (Karpo).
  TensorRef Projection(const std::string& module, std::string gguf_name, std::uint64_t cols,
                       std::uint64_t rows) {
    if (part_ == GemmaPart::kUtopia) {
      return Derive(Derived::Kind::kQ8FromBf16,
                    Source(module + ".weight", st::Dtype::kBF16, {rows, cols}),
                    std::move(gguf_name), GgmlType::kQ8_0, cols, rows);
    }
    if (model_.Find(prefix_ + module + ".weight") != nullptr) {
      Fail(prefix_ + module + " carries an unquantized weight beside its NVFP4 group");
    }
    const auto& packed = Source(module + ".weight_packed", st::Dtype::kU8, {rows, cols / 2});
    const auto& scales =
        Source(module + ".weight_scale", st::Dtype::kF8E4M3, {rows, cols / 16});
    const auto scalar = [&](const char* suffix) {
      const auto& tensor = Source(module + "." + suffix, st::Dtype::kF32, {1});
      float value = 0.0F;
      std::memcpy(&value, tensor.bytes.data(), sizeof(value));
      if (!std::isfinite(value) || !(value > 0.0F)) {
        Fail(prefix_ + module + "." + suffix + " must be positive and finite");
      }
      return value;
    };
    TensorRef t = Addressed(packed, std::move(gguf_name), kPackedNvfp4Type, cols, rows);
    t.nv_scales = scales.bytes.data();
    t.nv_weight_global_scale = scalar("weight_global_scale");
    t.nv_input_global_scale = scalar("input_global_scale");
    return t;
  }

  void Bind() {
    auto& w = weights_;
    const auto& c = w.config;
    const auto& embedding = Source("embed_tokens.weight", st::Dtype::kBF16, {kVocab, kHidden});
    w.vocab_size = static_cast<std::uint32_t>(kVocab);
    w.token_embd = Addressed(embedding, "token_embd.weight", GgmlType::kBF16, kHidden, kVocab);
    w.output = w.token_embd;  // tied
    w.output_norm = Norm("norm.weight", "output_norm.weight", kHidden);
    w.rope_factors.values.assign(kGlobalHeadDim / 2, 1e30F);
    std::fill_n(w.rope_factors.values.begin(), kRotatedPairs, 1.0F);
    for (std::uint32_t l = 0; l < kLayers; ++l) {
      const std::string hf = "layers." + std::to_string(l) + ".";
      const std::string gg = "blk." + std::to_string(l) + ".";
      const std::uint64_t head_dim = c.HeadDim(l);
      const std::uint64_t q_dim = c.QDim(l);
      const std::uint64_t kv_dim = c.KvDim(l);
      native_donor::LayerWeights layer;
      layer.attn_norm = Norm(hf + "input_layernorm.weight", gg + "attn_norm.weight", kHidden);
      layer.attn_q = Projection(hf + "self_attn.q_proj", gg + "attn_q.weight", kHidden, q_dim);
      layer.attn_k = Projection(hf + "self_attn.k_proj", gg + "attn_k.weight", kHidden, kv_dim);
      if (IsGlobal(l)) {
        // attention_k_eq_v: global layers have no V projection.
        if (model_.Find(prefix_ + hf + "self_attn.v_proj.weight") != nullptr ||
            model_.Find(prefix_ + hf + "self_attn.v_proj.weight_packed") != nullptr) {
          Fail("global layer " + std::to_string(l) + " carries a V projection");
        }
      } else {
        layer.attn_v =
            Projection(hf + "self_attn.v_proj", gg + "attn_v.weight", kHidden, kv_dim);
      }
      layer.attn_q_norm = Norm(hf + "self_attn.q_norm.weight", gg + "attn_q_norm.weight", head_dim);
      layer.attn_k_norm = Norm(hf + "self_attn.k_norm.weight", gg + "attn_k_norm.weight", head_dim);
      layer.attn_output =
          Projection(hf + "self_attn.o_proj", gg + "attn_output.weight", q_dim, kHidden);
      layer.post_attn_norm = Norm(hf + "post_attention_layernorm.weight",
                                  gg + "post_attention_norm.weight", kHidden);
      layer.ffn_norm = Norm(hf + "pre_feedforward_layernorm.weight", gg + "ffn_norm.weight", kHidden);
      layer.ffn_gate = Projection(hf + "mlp.gate_proj", gg + "ffn_gate.weight", kHidden, kFfn);
      layer.ffn_up = Projection(hf + "mlp.up_proj", gg + "ffn_up.weight", kHidden, kFfn);
      layer.ffn_down = Projection(hf + "mlp.down_proj", gg + "ffn_down.weight", kFfn, kHidden);
      layer.post_ffn_norm = Norm(hf + "post_feedforward_layernorm.weight",
                                 gg + "post_ffw_norm.weight", kHidden);
      const auto& scalar = Source(hf + "layer_scalar", st::Dtype::kBF16, {1});
      std::uint16_t bits = 0;
      std::memcpy(&bits, scalar.bytes.data(), sizeof(bits));
      layer.output_scale = common::Bf16ToFloat(bits);
      if (!std::isfinite(layer.output_scale)) {
        Fail(prefix_ + hf + "layer_scalar is not finite");
      }
      w.layers.push_back(std::move(layer));
    }
    // Every text-model tensor is used; the rest is the vision tower the
    // converter drops.
    for (const auto& tensor : model_.Tensors()) {
      const std::string_view name = tensor.name;
      if (name.starts_with(prefix_)) {
        if (!consumed_.contains(std::string(name))) {
          Fail("unexpected text-model tensor " + std::string(name));
        }
        continue;
      }
      const std::string_view rest =
          name.starts_with("model.") ? name.substr(6) : name;
      if (!rest.starts_with("vision_tower.") && !rest.starts_with("embed_vision.")) {
        Fail("unexpected tensor " + std::string(name));
      }
    }
  }

  std::filesystem::path directory_;
  GemmaPart part_;
  std::size_t threads_;
  common::SafetensorsFiles model_;
  common::SafetensorsFiles head_;
  std::vector<::gufo::core::GgufMappedRegion> regions_;
  std::string prefix_;
  std::deque<std::string> names_;
  std::deque<Derived> derived_;
  std::set<std::string> consumed_;
  native_donor::ModelWeights weights_;
  std::span<const float> readout_;
  Value decision_;
};

}  // namespace

std::unique_ptr<WeightSource> OpenPartSource(const std::filesystem::path& directory,
                                             GemmaPart part, PartOptions options) {
  return std::make_unique<PartSource>(directory, part, options);
}

}  // namespace reax::gemma
