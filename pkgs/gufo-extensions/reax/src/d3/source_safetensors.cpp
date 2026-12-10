// SPDX-License-Identifier: MIT
// Release route: D3-Ultra straight from the official part-d3u directory.
//
// Each GGUF tensor is reproduced from the released BF16 safetensors as
// tools/convert_d3_gufo.py wrote it (llama.cpp conversion/qwen.py at
// 1579b025: Qwen3_5TextModel through _LinearAttentionVReorderBase and
// Qwen3NextModel.modify_tensors, the source widened to FP32 first, BF16
// output with round-to-nearest-even) and llama-quantize then rewrote it
// (Q8_0 by ggml's reference row quantizer; the embedding, ssm_alpha,
// ssm_beta and ssm_out kept BF16; F32 kept F32):
//
//   language_model.embed_tokens.weight     token_embd.weight          BF16 verbatim
//   language_model.norm.weight             output_norm.weight         F32, x + 1
//   layers.L.input_layernorm.weight        blk.L.attn_norm.weight     F32, x + 1
//   layers.L.post_attention_layernorm      blk.L.post_attention_norm  F32, x + 1
//   layers.L.mlp.{gate,up,down}_proj       blk.L.ffn_{gate,up,down}   Q8_0
//   full attention (L % 4 == 3):
//   layers.L.self_attn.{q,k,v,o}_proj      blk.L.attn_{q,k,v,output}  Q8_0
//   layers.L.self_attn.{q,k}_norm          blk.L.attn_{q,k}_norm      F32, x + 1
//   linear attention (the 48 others), value heads regrouped (HfValueHead):
//   linear_attn.in_proj_qkv                blk.L.attn_qkv             Q8_0, V rows
//   linear_attn.in_proj_z                  blk.L.attn_gate            Q8_0, rows
//   linear_attn.in_proj_{a,b}              blk.L.ssm_{alpha,beta}     BF16, rows
//   linear_attn.A_log                      blk.L.ssm_a                F32, -exp(x)
//   linear_attn.dt_bias                    blk.L.ssm_dt.bias          F32
//   linear_attn.conv1d.weight [C,1,4]      blk.L.ssm_conv1d.weight    F32, V channels
//   linear_attn.norm.weight                blk.L.ssm_norm.weight      F32 (no + 1)
//   linear_attn.out_proj                   blk.L.ssm_out.weight       BF16, V columns
//   readout.safetensors weight             reax.readout.weight        F32 verbatim
//
// The vision tower is dropped, as the converter drops it. Nothing here reads
// the environment, starts a process or touches the network; the Python files
// of the part directory are never opened.
#include <algorithm>
#include <bit>
#include <cmath>
#include <cstring>
#include <deque>
#include <fstream>
#include <functional>
#include <gufo/ext/crypto.hpp>
#include <gufo/ext/platform/pages.hpp>
#include <map>
#include <mutex>
#include <set>
#include <stdexcept>
#include <thread>
#include <utility>
#include <vector>

#include "common/q8_quantize.hpp"
#include "common/safetensors_files.hpp"
#include "core.hpp"
#include "source.hpp"

#if defined(__FAST_MATH__)
#error "source_safetensors.cpp needs IEEE arithmetic: D3 tensors must equal the converter's"
#endif

namespace reax::d3 {
namespace {

namespace st = gufo::safetensors;
using gufo::core::GgmlType;

constexpr std::string_view kReadoutSha256 =
    "a60b7a43b4d5698c426338695daf1ce02d6e8c536ce56a980664330246ee88d7";
constexpr std::uint64_t kLayers = 64;
constexpr std::uint64_t kHidden = 5120;
constexpr std::uint64_t kFfn = 17408;
constexpr std::uint64_t kVocab = 248320;
constexpr std::uint64_t kAttentionHeads = 24;
constexpr std::uint64_t kKvHeads = 4;
constexpr std::uint64_t kAttentionHeadDim = 256;
constexpr std::uint64_t kKeyHeads = 16;      // linear attention
constexpr std::uint64_t kValueHeads = 48;    // linear attention
constexpr std::uint64_t kLinearHeadDim = 128;
constexpr std::uint64_t kQkChannels = 2 * kKeyHeads * kLinearHeadDim;  // 4096
constexpr std::uint64_t kInner = kValueHeads * kLinearHeadDim;         // 6144
constexpr std::uint64_t kConvKernel = 4;
constexpr std::size_t kSmallJson = std::size_t{4} << 20U;
// tokenizer.json is 12.8 MB in the release.
constexpr std::size_t kTokenizerJsonBytes = std::size_t{64} << 20U;
constexpr std::size_t kChunkBytes = std::size_t{8} << 20U;
constexpr std::size_t kQ8BlockBytes = 34;

static_assert(HfValueHead(1) == 3 && HfValueHead(16) == 1 && HfValueHead(47) == 47);
static_assert(NativeValueHead(HfValueHead(29)) == 29 && NativeValueHead(3) == 1);

[[noreturn]] void Fail(const std::string& message) {
  throw std::runtime_error("reax D3 part: " + message);
}

// ---- config.json and decision_config.json ------------------------------------

const Value* Member(const Value& object, const char* name, const std::string& where) {
  const auto* value = object.is_object() ? object.find(name) : nullptr;
  if (value == nullptr) Fail(where + " has no " + name);
  return value;
}

void RequireNumber(const Value& object, const char* name, double expected,
                   const std::string& where) {
  const auto& value = *Member(object, name, where);
  if (!value.is_number() || value.as_double() != expected)
    Fail(where + "." + name + " is " + value.dump() + ", expected " + Value(expected).dump());
}

void RequireString(const Value& object, const char* name, std::string_view expected,
                   const std::string& where) {
  const auto& value = *Member(object, name, where);
  if (!value.is_string() || value.str() != expected)
    Fail(where + "." + name + " is " + value.dump() + ", expected \"" + std::string(expected) +
         "\"");
}

void RequireBool(const Value& object, const char* name, bool expected, const std::string& where) {
  const auto& value = *Member(object, name, where);
  if (!value.is_bool() || value.as_bool() != expected)
    Fail(where + "." + name + " is " + value.dump() + ", expected " +
         (expected ? "true" : "false"));
}

void RequireNumbers(const Value& object, const char* name, std::initializer_list<double> expected,
                    const std::string& where) {
  const auto& value = *Member(object, name, where);
  bool same = value.is_array() && value.size() == expected.size();
  for (std::size_t i = 0; same && i < expected.size(); ++i) {
    const auto& item = value.items()[i];
    same = item.is_number() && item.as_double() == expected.begin()[i];
  }
  if (!same) Fail(where + "." + name + " is " + value.dump());
}

bool NamesLoop(const Value& object) {
  for (const auto& [key, unused] : object.members())
    if (key.find("loop") != std::string::npos) return true;
  return false;
}

// What convert_d3_gufo.py validate_metadata pins, plus the values the engine
// hard-codes (RoPE, epsilon, gate, vocabulary).
void CheckConfig(const Value& config) {
  const std::string top = "config.json";
  RequireString(config, "model_type", "qwen3_5", top);
  RequireBool(config, "tie_word_embeddings", false, top);
  const auto& t = *Member(config, "text_config", top);
  const std::string where = "config.json text_config";
  RequireString(t, "model_type", "qwen3_5_text", where);
  RequireNumber(t, "hidden_size", kHidden, where);
  RequireNumber(t, "intermediate_size", kFfn, where);
  RequireNumber(t, "num_hidden_layers", kLayers, where);
  RequireNumber(t, "num_attention_heads", kAttentionHeads, where);
  RequireNumber(t, "num_key_value_heads", kKvHeads, where);
  RequireNumber(t, "head_dim", kAttentionHeadDim, where);
  RequireNumber(t, "linear_num_key_heads", kKeyHeads, where);
  RequireNumber(t, "linear_num_value_heads", kValueHeads, where);
  RequireNumber(t, "linear_key_head_dim", kLinearHeadDim, where);
  RequireNumber(t, "linear_value_head_dim", kLinearHeadDim, where);
  RequireNumber(t, "linear_conv_kernel_dim", kConvKernel, where);
  RequireNumber(t, "full_attention_interval", 4, where);
  RequireNumber(t, "vocab_size", kVocab, where);
  RequireNumber(t, "rms_norm_eps", 1e-6, where);
  RequireNumber(t, "partial_rotary_factor", 0.25, where);
  RequireString(t, "hidden_act", "silu", where);
  RequireBool(t, "attn_output_gate", true, where);
  RequireBool(t, "attention_bias", false, where);
  RequireBool(t, "tie_word_embeddings", false, where);
  const auto& rope = *Member(t, "rope_parameters", where);
  RequireNumber(rope, "rope_theta", 1e7, where + ".rope_parameters");
  RequireNumber(rope, "partial_rotary_factor", 0.25, where + ".rope_parameters");
  RequireBool(rope, "mrope_interleaved", true, where + ".rope_parameters");
  RequireNumbers(rope, "mrope_section", {11, 11, 10}, where + ".rope_parameters");
  const auto& types = *Member(t, "layer_types", where);
  if (!types.is_array() || types.size() != kLayers) Fail(where + ".layer_types must list 64 layers");
  for (std::uint64_t l = 0; l < kLayers; ++l) {
    const auto& type = types.items()[l];
    if (!type.is_string() ||
        type.str() != (l % 4 == 3 ? "full_attention" : "linear_attention"))
      Fail("unexpected D3 attention layer order");
  }
  if (NamesLoop(config) || NamesLoop(t))
    Fail("this loader supports the released 64-once D3 checkpoint only");
}

DecisionContract CheckDecisionConfig(const Value& d) {
  const std::string where = "decision_config.json";
  RequireString(d, "format_id", "d3-code-readout-v1", where);
  RequireString(d, "prompt", "d3", where);
  RequireString(d, "prompt_layout", "header-v1", where);
  RequireString(d, "attention_mode", "prefix_bidir", where);
  RequireString(d, "readout_dtype", "float32", where);
  RequireString(d, "pooling", "last", where);
  DecisionContract contract;
  const auto& codes = *Member(d, "codes", where);
  const auto& ids = *Member(d, "token_ids", where);
  if (!codes.is_array() || !ids.is_array() || codes.size() != 255 || ids.size() != 255)
    Fail(where + " needs the published 255 answer codes and token ids");
  for (const auto& code : codes.items()) {
    if (!code.is_string()) Fail(where + ".codes holds a non-string");
    contract.codes.push_back(code.str());
  }
  for (const auto& id : ids.items()) {
    if (!id.is_number() || id.as_double() < 0 || id.as_double() >= static_cast<double>(kVocab) ||
        id.as_double() != std::floor(id.as_double()))
      Fail(where + ".token_ids holds " + id.dump());
    contract.token_ids.push_back(static_cast<std::uint32_t>(id.as_double()));
  }
  const auto& table = *Member(d, "temperature_by_questions", where);
  RequireNumbers(table, "max_questions", {1, 4, 16}, where + ".temperature_by_questions");
  RequireNumbers(table, "temperature", {1.046, 1, 1, 1}, where + ".temperature_by_questions");
  contract.temperature_bounds = {1, 4, 16};
  contract.temperatures = {1.046, 1.0, 1.0, 1.0};
  return contract;
}

std::string ReadBounded(const std::filesystem::path& path, std::size_t max_bytes) {
  std::ifstream input(path, std::ios::binary);
  if (!input) Fail("cannot open " + path.string());
  std::string text;
  std::vector<char> block(std::size_t{1} << 20U);
  while (input.read(block.data(), static_cast<std::streamsize>(block.size())) ||
         input.gcount() > 0) {
    const auto count = static_cast<std::size_t>(input.gcount());
    if (text.size() + count > max_bytes)
      Fail(path.string() + " is larger than " + std::to_string(max_bytes) + " bytes");
    text.append(block.data(), count);
  }
  if (input.bad()) Fail("cannot read " + path.string());
  return text;
}

// The converter's A_log values (torch 2.13 -exp, FP32) on inputs where
// glibc's expf rounds the other way: a build whose arithmetic differs (fast
// math, another exp) fails here rather than producing different ssm_a bytes.
void CheckConverterArithmetic() {
  constexpr std::pair<float, std::uint32_t> kKnown[] = {
      {-3.921875F, 0xbca23bd8U}, {-3.0625F, 0xbd3f928eU},  {3.5625F, 0xc20d013eU},
      {1.7734375F, 0xc0bc83a4U}, {1.09375F, 0xc03f1196U},  {-1.203125F, 0xbe99baf4U}};
  for (const auto& [x, bits] : kKnown)
    if (std::bit_cast<std::uint32_t>(NegatedTorchExp(x)) != bits)
      Fail("this build does not reproduce the converter's FP32 exp");
  if (std::bit_cast<std::uint32_t>(1.0F + 0x1.fffffep-25F) != 0x3f800000U)
    Fail("this build does not round FP32 additions to nearest even");
}

// ---- Tensor recipes ----------------------------------------------------------

enum class Kind : std::uint8_t {
  kVerbatim,     // bytes as released (token_embd, readout)
  kQ8,           // BF16 [rows][cols] -> Q8_0 rows, rows regrouped
  kBf16Rows,     // BF16 [rows][cols], rows regrouped
  kBf16Columns,  // BF16 [rows][cols], value-head column groups regrouped
  kF32,          // BF16 [rows][cols] -> F32 through `op`, rows regrouped
};
enum class Op : std::uint8_t { kWiden, kPlusOne, kNegatedExp };

struct Recipe {
  Kind kind{Kind::kVerbatim};
  Op op{Op::kWiden};
  const common::SafetensorsTensor* source{nullptr};
  std::uint64_t rows{0}, cols{0};  // source as [rows][cols]
  // Rows [0, fixed_rows) keep their place; with head_rows != 0 the rest are
  // 48 value heads of head_rows rows each, regrouped from grouped (HF) to
  // tiled (GGUF) order. For kBf16Columns, head_rows is the column group size.
  std::uint64_t fixed_rows{0}, head_rows{0};
};

std::uint64_t OutputRow(const Recipe& r, std::uint64_t row) noexcept {
  if (r.head_rows == 0 || row < r.fixed_rows) return row;
  const auto v = row - r.fixed_rows;
  return r.fixed_rows + NativeValueHead(v / r.head_rows) * r.head_rows + v % r.head_rows;
}

std::uint16_t LoadBf16(const std::uint8_t* p) noexcept {
  std::uint16_t bits = 0;
  std::memcpy(&bits, p, sizeof(bits));
  return bits;
}

float Apply(Op op, float x) noexcept {
  switch (op) {
    case Op::kWiden: return x;
    case Op::kPlusOne: return x + 1.0F;  // FP32 add, as torch adds in FP32
    case Op::kNegatedExp: return NegatedTorchExp(x);
  }
  return x;
}

// Visits [data, data + bytes) in page-aligned chunks of the mapping from up
// to `workers` threads and calls run(first, last, pointer) for every maximal
// range of whole `unit`-byte units inside one chunk; each chunk's pages are
// dropped from this process afterwards (gufo::platform::VisitMappedChunks).
// Units that straddle two chunks run afterwards straight from the mapping.
using UnitRun = std::function<void(std::size_t, std::size_t, const std::uint8_t*)>;
void VisitUnits(const std::uint8_t* data, std::size_t bytes, std::size_t unit,
                std::size_t workers, const UnitRun& run) {
  const std::size_t units = bytes / unit;
  if (!gufo::platform::CanVisitMappedChunks()) {
    const std::size_t count = std::max<std::size_t>(1, std::min(workers, units));
    std::vector<std::jthread> pool;
    for (std::size_t w = 0; w < count; ++w) {
      const std::size_t first = units * w / count, last = units * (w + 1) / count;
      if (last > first) pool.emplace_back([&, first, last] { run(first, last, data + first * unit); });
    }
    return;
  }
  const std::size_t page = gufo::platform::SystemPageSize();
  const auto address = reinterpret_cast<std::uintptr_t>(data);
  const std::uintptr_t aligned = address / page * page;
  const std::size_t lead = address - aligned;
  const std::size_t chunk = std::max<std::size_t>(page, kChunkBytes / page * page);
  std::mutex mutex;
  std::vector<std::size_t> straddling;
  gufo::platform::VisitMappedChunks(
      reinterpret_cast<const void*>(aligned), lead + bytes, chunk,
      std::max<std::size_t>(1, workers),
      [&](std::size_t, std::size_t offset, const void*, std::size_t size) {
        const std::size_t begin = offset > lead ? offset - lead : 0;
        const std::size_t end = std::min(offset + size > lead ? offset + size - lead : 0, bytes);
        if (end <= begin) return true;
        const std::size_t first = (begin + unit - 1) / unit, last = end / unit;
        if (last > first) run(first, last, data + first * unit);
        if (end % unit != 0 && end < bytes) {
          std::lock_guard lock(mutex);
          straddling.push_back(end / unit);
        }
        return true;
      });
  for (const auto u : straddling) run(u, u + 1, data + u * unit);
}

class PartSource final : public WeightSource {
 public:
  PartSource(std::filesystem::path directory, PartOptions options)
      : directory_(std::move(directory)),
        threads_(options.threads != 0
                     ? options.threads
                     : std::max<std::size_t>(1, std::thread::hardware_concurrency())),
        model_(common::SafetensorsFiles::FromIndex(directory_)),
        head_(directory_, {"readout.safetensors"}) {
    CheckConverterArithmetic();
    CheckConfig(common::ReadJsonFile(directory_ / "config.json", kSmallJson));
    contract_ = CheckDecisionConfig(
        common::ReadJsonFile(directory_ / "decision_config.json", kSmallJson));
    regions_ = model_.MappedRegions();
    for (auto& region : head_.MappedRegions()) regions_.push_back(std::move(region));
    tensors_ = detail::D3Layout(ArtifactPrecision::kQ8Candidate);
    recipes_.resize(tensors_.size());
    for (std::size_t i = 0; i < tensors_.size(); ++i) by_name_.emplace(tensors_[i].name, i);
    BindReadout();
    Bind();
    // The engine reads output_norm on the host: 20 KB, materialized once.
    output_norm_.resize(kHidden);
    const auto* norm = Find("output_norm.weight");
    Materialize(*norm, std::span(reinterpret_cast<std::uint8_t*>(output_norm_.data()),
                                 output_norm_.size() * sizeof(float)));
  }

  std::span<const SourceTensor> Tensors() const override { return tensors_; }
  const SourceTensor* Find(std::string_view name) const override {
    const auto found = by_name_.find(name);
    return found == by_name_.end() ? nullptr : &tensors_[found->second];
  }
  std::span<const gufo::core::GgufMappedRegion> Regions() const override { return regions_; }

  void Materialize(const SourceTensor& tensor, std::span<std::uint8_t> out) const override {
    if (tensors_.empty() || &tensor < tensors_.data() || &tensor >= tensors_.data() + tensors_.size())
      throw std::invalid_argument("reax D3 part: " + tensor.name + " is not a tensor of this source");
    if (out.size() != tensor.size_bytes)
      throw std::invalid_argument("reax D3 part: the buffer for " + tensor.name + " must hold " +
                                  std::to_string(tensor.size_bytes) + " bytes");
    const auto& r = recipes_[static_cast<std::size_t>(&tensor - tensors_.data())];
    const auto* source = reinterpret_cast<const std::uint8_t*>(r.source->bytes.data());
    const std::size_t bytes = r.source->bytes.size();
    // Small tensors (norms, A_log, conv) visit in one worker.
    const std::size_t workers = bytes >= 2 * kChunkBytes ? threads_ : 1;
    std::uint8_t* const o = out.data();
    switch (r.kind) {
      case Kind::kVerbatim:
        VisitUnits(source, bytes, 1, workers, [o](std::size_t first, std::size_t last,
                                                  const std::uint8_t* p) {
          std::memcpy(o + first, p, last - first);
        });
        return;
      case Kind::kQ8: {
        const std::uint64_t blocks_per_row = r.cols / 32;
        VisitUnits(source, bytes, 64, workers,
                   [&r, o, blocks_per_row](std::size_t first, std::size_t last,
                                           const std::uint8_t* p) {
                     while (first < last) {
                       const std::uint64_t row = first / blocks_per_row;
                       const std::uint64_t column = first % blocks_per_row;
                       const std::size_t run =
                           std::min<std::size_t>(last, (row + 1) * blocks_per_row) - first;
                       common::QuantizeQ8RowsFromBf16(
                           reinterpret_cast<const std::uint16_t*>(p), run * 32,
                           o + (OutputRow(r, row) * blocks_per_row + column) * kQ8BlockBytes);
                       p += run * 64;
                       first += run;
                     }
                   });
        return;
      }
      case Kind::kBf16Rows: {
        const std::size_t row_bytes = r.cols * 2;
        VisitUnits(source, bytes, row_bytes, workers,
                   [&r, o, row_bytes](std::size_t first, std::size_t last, const std::uint8_t* p) {
                     for (; first < last; ++first, p += row_bytes)
                       std::memcpy(o + OutputRow(r, first) * row_bytes, p, row_bytes);
                   });
        return;
      }
      case Kind::kBf16Columns: {
        const std::uint64_t groups = r.cols / r.head_rows;  // per row
        const std::size_t group_bytes = r.head_rows * 2;
        const std::size_t row_bytes = r.cols * 2;
        VisitUnits(source, bytes, group_bytes, workers,
                   [o, groups, group_bytes, row_bytes](std::size_t first, std::size_t last,
                                                       const std::uint8_t* p) {
                     for (; first < last; ++first, p += group_bytes) {
                       const std::uint64_t row = first / groups;
                       const std::uint64_t group = first % groups;
                       std::memcpy(o + row * row_bytes + NativeValueHead(group) * group_bytes, p,
                                   group_bytes);
                     }
                   });
        return;
      }
      case Kind::kF32: {
        const std::size_t row_bytes = r.cols * 2;
        VisitUnits(source, bytes, row_bytes, workers,
                   [&r, o](std::size_t first, std::size_t last, const std::uint8_t* p) {
                     for (; first < last; ++first) {
                       float* to = reinterpret_cast<float*>(o) + OutputRow(r, first) * r.cols;
                       for (std::uint64_t c = 0; c < r.cols; ++c, p += 2) {
                         const float value = Apply(r.op, common::Bf16ToFloat(LoadBf16(p)));
                         std::memcpy(to + c, &value, sizeof(value));
                       }
                     }
                   });
        return;
      }
    }
  }

  std::span<const float> Readout() const override { return readout_; }
  std::span<const float> OutputNorm() const override { return output_norm_; }
  const DecisionContract& Contract() const override { return contract_; }

  std::unique_ptr<gufo::tokenization::QwenTokenizer> CreateTokenizer() const override {
    const auto text = ReadBounded(directory_ / "tokenizer.json", kTokenizerJsonBytes);
    std::string error;
    auto tokenizer =
        gufo::tokenization::QwenTokenizer::CreateFromTokenizerJson(text, kVocab, &error);
    if (!tokenizer) Fail("tokenizer.json: " + error);
    return tokenizer;
  }

  ArtifactPrecision Precision() const override { return ArtifactPrecision::kQ8Candidate; }
  std::string Describe() const override { return "part " + directory_.string(); }

 private:
  void BindReadout() {
    if (head_.Tensors().size() != 1) Fail("readout.safetensors must hold exactly one tensor");
    const auto& weight = head_.Require("weight", st::Dtype::kF32, {255, kHidden});
    if (reinterpret_cast<std::uintptr_t>(weight.bytes.data()) % alignof(float) != 0)
      Fail("readout.safetensors weight is not 4-byte aligned");
    if (gufo::crypto::Sha256FileHex(directory_ / "readout.safetensors") != kReadoutSha256)
      Fail("readout.safetensors differs from the pinned release bytes");
    readout_ = {reinterpret_cast<const float*>(weight.bytes.data()), std::size_t{255} * kHidden};
    Recipe recipe;
    recipe.source = &weight;
    Assign("reax.readout.weight", recipe, GgmlType::kF32, weight.bytes.data());
  }

  const common::SafetensorsTensor& Source(const std::string& suffix,
                                          std::initializer_list<std::uint64_t> shape) {
    const auto name = "language_model." + suffix;
    const auto& tensor = model_.Require(name, st::Dtype::kBF16, shape);
    if (reinterpret_cast<std::uintptr_t>(tensor.bytes.data()) % 2 != 0)
      Fail("tensor " + name + " is not 2-byte aligned");
    if (!consumed_.insert(name).second) Fail("tensor " + name + " is bound twice");
    return tensor;
  }

  // Binds a GGUF tensor of the layout to its recipe, checking that the
  // recipe produces the layout's type and element count.
  void Assign(const std::string& gguf_name, const Recipe& recipe, GgmlType produced,
              const void* mapped = nullptr) {
    const auto found = by_name_.find(gguf_name);
    if (found == by_name_.end()) Fail("no engine tensor " + gguf_name);
    auto& tensor = tensors_[found->second];
    if (recipes_[found->second].source != nullptr) Fail(gguf_name + " is bound twice");
    if (tensor.type != produced || tensor.ElementCount() != recipe.source->Elements())
      Fail(gguf_name + " would be produced as " + std::string(gufo::core::ToString(produced)) +
           " from " + recipe.source->Describe());
    tensor.mapped = mapped;
    recipes_[found->second] = recipe;
  }

  void Q8(const std::string& suffix, const std::string& gguf_name, std::uint64_t rows,
          std::uint64_t cols, std::uint64_t fixed_rows = 0, std::uint64_t head_rows = 0) {
    Recipe r;
    r.kind = Kind::kQ8;
    r.source = &Source(suffix, {rows, cols});
    r.rows = rows;
    r.cols = cols;
    r.fixed_rows = fixed_rows;
    r.head_rows = head_rows;
    Assign(gguf_name, r, GgmlType::kQ8_0);
  }

  void F32(const std::string& suffix, const std::string& gguf_name,
           std::initializer_list<std::uint64_t> shape, std::uint64_t rows, std::uint64_t cols,
           Op op, std::uint64_t fixed_rows = 0, std::uint64_t head_rows = 0) {
    Recipe r;
    r.kind = Kind::kF32;
    r.op = op;
    r.source = &Source(suffix, shape);
    r.rows = rows;
    r.cols = cols;
    r.fixed_rows = fixed_rows;
    r.head_rows = head_rows;
    Assign(gguf_name, r, GgmlType::kF32);
  }

  void Bind() {
    {
      Recipe r;
      r.source = &Source("embed_tokens.weight", {kVocab, kHidden});
      Assign("token_embd.weight", r, GgmlType::kBF16, r.source->bytes.data());
    }
    F32("norm.weight", "output_norm.weight", {kHidden}, kHidden, 1, Op::kPlusOne);
    for (std::uint64_t l = 0; l < kLayers; ++l) {
      const std::string hf = "layers." + std::to_string(l) + ".";
      const std::string gg = "blk." + std::to_string(l) + ".";
      F32(hf + "input_layernorm.weight", gg + "attn_norm.weight", {kHidden}, kHidden, 1,
          Op::kPlusOne);
      F32(hf + "post_attention_layernorm.weight", gg + "post_attention_norm.weight", {kHidden},
          kHidden, 1, Op::kPlusOne);
      Q8(hf + "mlp.gate_proj.weight", gg + "ffn_gate.weight", kFfn, kHidden);
      Q8(hf + "mlp.up_proj.weight", gg + "ffn_up.weight", kFfn, kHidden);
      Q8(hf + "mlp.down_proj.weight", gg + "ffn_down.weight", kHidden, kFfn);
      if (l % 4 == 3) {
        constexpr std::uint64_t q_rows = 2 * kAttentionHeads * kAttentionHeadDim;  // with gate
        constexpr std::uint64_t kv_rows = kKvHeads * kAttentionHeadDim;
        Q8(hf + "self_attn.q_proj.weight", gg + "attn_q.weight", q_rows, kHidden);
        Q8(hf + "self_attn.k_proj.weight", gg + "attn_k.weight", kv_rows, kHidden);
        Q8(hf + "self_attn.v_proj.weight", gg + "attn_v.weight", kv_rows, kHidden);
        Q8(hf + "self_attn.o_proj.weight", gg + "attn_output.weight", kHidden,
           kAttentionHeads * kAttentionHeadDim);
        F32(hf + "self_attn.q_norm.weight", gg + "attn_q_norm.weight", {kAttentionHeadDim},
            kAttentionHeadDim, 1, Op::kPlusOne);
        F32(hf + "self_attn.k_norm.weight", gg + "attn_k_norm.weight", {kAttentionHeadDim},
            kAttentionHeadDim, 1, Op::kPlusOne);
        continue;
      }
      const std::string la = hf + "linear_attn.";
      Q8(la + "in_proj_qkv.weight", gg + "attn_qkv.weight", kQkChannels + kInner, kHidden,
         kQkChannels, kLinearHeadDim);
      Q8(la + "in_proj_z.weight", gg + "attn_gate.weight", kInner, kHidden, 0, kLinearHeadDim);
      for (const auto& [hf_name, gguf_name] :
           {std::pair{"in_proj_a.weight", "ssm_alpha.weight"},
            std::pair{"in_proj_b.weight", "ssm_beta.weight"}}) {
        Recipe r;
        r.kind = Kind::kBf16Rows;
        r.source = &Source(la + hf_name, {kValueHeads, kHidden});
        r.rows = kValueHeads;
        r.cols = kHidden;
        r.head_rows = 1;
        Assign(gg + gguf_name, r, GgmlType::kBF16);
      }
      F32(la + "A_log", gg + "ssm_a", {kValueHeads}, kValueHeads, 1, Op::kNegatedExp, 0, 1);
      F32(la + "dt_bias", gg + "ssm_dt.bias", {kValueHeads}, kValueHeads, 1, Op::kWiden, 0, 1);
      F32(la + "conv1d.weight", gg + "ssm_conv1d.weight", {kQkChannels + kInner, 1, kConvKernel},
          kQkChannels + kInner, kConvKernel, Op::kWiden, kQkChannels, kLinearHeadDim);
      F32(la + "norm.weight", gg + "ssm_norm.weight", {kLinearHeadDim}, kLinearHeadDim, 1,
          Op::kWiden);
      {
        Recipe r;
        r.kind = Kind::kBf16Columns;
        r.source = &Source(la + "out_proj.weight", {kHidden, kInner});
        r.rows = kHidden;
        r.cols = kInner;
        r.head_rows = kLinearHeadDim;
        Assign(gg + "ssm_out.weight", r, GgmlType::kBF16);
      }
    }
    for (std::size_t i = 0; i < tensors_.size(); ++i)
      if (recipes_[i].source == nullptr) Fail("engine tensor " + tensors_[i].name + " has no source");
    // Every text tensor is used. The rest is what the converter drops: the
    // vision tower (and MTP or an LM head, which this release does not carry).
    for (const auto& tensor : model_.Tensors()) {
      const std::string name(tensor.name);
      if (name.starts_with("language_model.")) {
        if (!consumed_.contains(name)) Fail("unexpected text-model tensor " + name);
      } else if (!name.starts_with("visual.") && !name.starts_with("mtp.") &&
                 name != "lm_head.weight") {
        Fail("unexpected tensor " + name);
      }
    }
  }

  std::filesystem::path directory_;
  std::size_t threads_;
  common::SafetensorsFiles model_;
  common::SafetensorsFiles head_;
  std::vector<gufo::core::GgufMappedRegion> regions_;
  std::vector<SourceTensor> tensors_;
  std::vector<Recipe> recipes_;
  std::map<std::string, std::size_t, std::less<>> by_name_;
  std::set<std::string> consumed_;
  std::span<const float> readout_;
  std::vector<float> output_norm_;
  DecisionContract contract_;
};

}  // namespace

std::unique_ptr<WeightSource> OpenPartSource(const std::filesystem::path& directory,
                                             PartOptions options) {
  return std::make_unique<PartSource>(directory, options);
}

}  // namespace reax::d3
