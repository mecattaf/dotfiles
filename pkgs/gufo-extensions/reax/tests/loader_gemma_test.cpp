// SPDX-License-Identifier: Apache-2.0
// L1 CPU test of the Gemma release-route loaders (no GPU). Subcommands:
//   q8-selftest
//       the rounding and half conversion behind reax::common::QuantizeQ8Rows.
//   vocab  PART_DIR VOCAB_ONLY.gguf
//       the vocabulary built from tokenizer.json equals the converter's GGUF
//       vocabulary: tokens, types, merges, bos/eos/pad/unk, add_bos.
//   sources PART_DIR CONVERTED.gguf utopia|karpo
//       the part source binds the same configuration, tensor layout, layer
//       scalars and readout as the GGUF dev route, and its decision-config and
//       precision hooks accept the release and reject a tampered config.
//   tokens PART_DIR VOCAB_ONLY.gguf REQUESTS.jsonl...
//       every request encodes to identical layouts (ids, positions, segments,
//       markers, option counts) or fails identically with both tokenizers.
//   tensors PART_DIR utopia|karpo MANIFEST.json|o2:RECEIPT.json [--threads N]
//           [--limit K] [--only-listed]
//       streams every tensor the source produces, in GGUF names, and compares
//       name, type, shape, size and SHA-256 with a C1 GGUF manifest. Karpo's
//       packed projections are decoded on the host with nv4_ct semantics
//       ((E2M1 x E4M3FN) x (1 / weight_global_scale) in FP32, then BF16 RNE),
//       which is what the dequantized GGUF (and O2's 410 hashes) hold.
//   release [ROOT]
//       opens the Utopia and Karpo parts of a REAX-1.4 release at ROOT (CPU
//       only, no weight payload read) and checks that each yields a decision
//       source with weights, a tokenizer and a readout. Exit status 77 (ctest:
//       skipped) when ROOT is empty.
// Output: one JSON object on stdout. Exit status 0 only when everything matches.
#include <gufo/ext/crypto.hpp>
#include <gufo/ext/gguf_reader.hpp>
#include <gufo/ext/platform/pages.hpp>

#include <algorithm>
#include <atomic>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <future>
#include <iostream>
#include <map>
#include <random>
#include <string>
#include <thread>
#include <vector>

#include <sys/mman.h>

#include "common/q8_quantize.hpp"
#include "common/safetensors_files.hpp"
#include "protocol.hpp"
#include "source.hpp"
#include "tokenizer_json.hpp"

namespace {

using reax::Value;
using reax::gemma::native_donor::TensorRef;
using reax::gemma::native_donor::Tokenizer;
using Clock = std::chrono::steady_clock;

double Seconds(Clock::time_point since) {
  return std::chrono::duration<double>(Clock::now() - since).count();
}

// ---- process memory (test only) --------------------------------------------

struct Memory {
  std::uint64_t rss_anon_kib{0}, rss_file_kib{0}, hwm_kib{0};
};
Memory ReadMemory() {
  std::ifstream in("/proc/self/status");
  Memory m;
  std::string line;
  while (std::getline(in, line)) {
    const auto colon = line.find(':');
    if (colon == std::string::npos) continue;
    const auto key = line.substr(0, colon);
    std::uint64_t* field = key == "RssAnon" ? &m.rss_anon_kib
                           : key == "RssFile" ? &m.rss_file_kib
                           : key == "VmHWM"   ? &m.hwm_kib
                                              : nullptr;
    if (field != nullptr) *field = std::stoull(line.substr(colon + 1));
  }
  return m;
}
class PeakSampler {
 public:
  PeakSampler() : thread_([this](std::stop_token stop) {
      while (!stop.stop_requested()) {
        const auto m = ReadMemory();
        anon_ = std::max<std::uint64_t>(anon_, m.rss_anon_kib);
        file_ = std::max<std::uint64_t>(file_, m.rss_file_kib);
        total_ = std::max<std::uint64_t>(total_, m.rss_anon_kib + m.rss_file_kib);
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
      }
    }) {}
  Value Report() {
    thread_.request_stop();
    thread_.join();
    Value out = Value::object();
    out["peak_rss_anon_mib"] = static_cast<double>(anon_) / 1024.0;
    out["peak_rss_file_mib"] = static_cast<double>(file_) / 1024.0;
    out["peak_rss_mib_sampled"] = static_cast<double>(total_) / 1024.0;
    out["vm_hwm_mib"] = static_cast<double>(ReadMemory().hwm_kib) / 1024.0;
    return out;
  }
 private:
  std::atomic<std::uint64_t> anon_{0}, file_{0}, total_{0};
  std::jthread thread_;
};

// ---- q8-selftest -------------------------------------------------------------

int Release(const std::string& root) {
  if (root.empty()) {
    std::cout << "no model root (REAX_TEST_MODEL_ROOT); skipping\n";
    return 77;
  }
  Value out = Value::object();
  bool ok = true;
  for (const auto& [name, part] : {std::pair{"part-utopia", reax::gemma::GemmaPart::kUtopia},
                                   std::pair{"part-karpo", reax::gemma::GemmaPart::kKarpo}}) {
    const auto source = reax::gemma::OpenPartSource(std::filesystem::path(root) / name, part);
    const bool good = !source->Readout().empty() && source->CreateTokenizer() != nullptr;
    out[name] = good;
    ok = ok && good;
  }
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

int Q8SelfTest() {
  Value out = Value::object();
  bool ok = true;
  // 1. The rounding must equal roundf: blocks with amax = 127 give d = 1 and
  //    id = 1, so each code is roundf of the value itself. Every float in
  //    [-127, 127] with a bit-pattern stride of 3, both signs.
  std::uint64_t compared = 0, wrong = 0;
  {
    std::vector<float> block(32);
    std::uint8_t q[34];
    for (std::uint32_t u = 0; u <= std::bit_cast<std::uint32_t>(127.0F); u += 3) {
      for (const float sign : {1.0F, -1.0F}) {
        const float v = sign * std::bit_cast<float>(u);
        block[0] = 127.0F;
        for (int j = 1; j < 32; ++j) block[j] = v;
        reax::common::QuantizeQ8Rows(block.data(), 32, q);
        ++compared;
        if (static_cast<std::int8_t>(q[3]) != static_cast<std::int8_t>(std::roundf(v))) ++wrong;
      }
    }
  }
  out["rounding_compared"] = compared;
  out["rounding_mismatches"] = wrong;
  ok = ok && wrong == 0;
  // 2. The block scale: d = amax / 127 stored as binary16 by RNE. Compare
  //    with the compiler's _Float16 conversion (RNE) on random amax values.
  std::mt19937 rng(20261210);
  std::uniform_real_distribution<float> exponent(-30.0F, 20.0F);
  std::uint64_t half_wrong = 0;
  const int samples = 2000000;
  std::vector<float> block(32, 0.0F);
  std::uint8_t q[34];
  for (int i = 0; i < samples; ++i) {
    const float amax = std::exp2(exponent(rng)) * (1.0F + static_cast<float>(rng() % 1000) / 1000.0F);
    block[5] = -amax;
    reax::common::QuantizeQ8Rows(block.data(), 32, q);
    std::uint16_t got = 0;
    std::memcpy(&got, q, 2);
    const _Float16 h = static_cast<_Float16>(amax / 127.0F);
    if (got != std::bit_cast<std::uint16_t>(h)) ++half_wrong;
  }
  out["half_samples"] = samples;
  out["half_mismatches"] = half_wrong;
  ok = ok && half_wrong == 0;
  // 3. BF16 entry point equals widening then the FP32 entry point.
  std::uniform_int_distribution<int> any(0, 0xffff);
  std::vector<std::uint16_t> raw(32 * 4096);
  for (auto& b : raw) {
    do b = static_cast<std::uint16_t>(any(rng)); while (((b >> 7) & 0xff) == 0xff);
  }
  std::vector<float> wide(raw.size());
  for (std::size_t i = 0; i < raw.size(); ++i) wide[i] = reax::common::Bf16ToFloat(raw[i]);
  std::vector<std::uint8_t> a(raw.size() / 32 * 34), b(a.size());
  reax::common::QuantizeQ8RowsFromBf16(raw.data(), raw.size(), a.data());
  reax::common::QuantizeQ8Rows(wide.data(), wide.size(), b.data());
  out["bf16_entry_equal"] = a == b;
  ok = ok && a == b;
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

// ---- vocabulary ----------------------------------------------------------------

Tokenizer::Vocabulary VocabularyFromGguf(const gufo::core::GgufReader& reader) {
  Tokenizer::Vocabulary v;
  for (auto token : reader.GetMetadataStringArray("tokenizer.ggml.tokens")) v.tokens.emplace_back(token);
  for (auto merge : reader.GetMetadataStringArray("tokenizer.ggml.merges")) v.merges.emplace_back(merge);
  const auto* types = reader.FindMetadata("tokenizer.ggml.token_type");
  if (types != nullptr) {
    if (const auto* s = std::get_if<std::vector<std::int64_t>>(&types->value)) {
      for (auto value : *s) v.types.push_back(static_cast<reax::gemma::native_donor::TokenType>(value));
    } else if (const auto* u = std::get_if<std::vector<std::uint64_t>>(&types->value)) {
      for (auto value : *u) v.types.push_back(static_cast<reax::gemma::native_donor::TokenType>(value));
    }
  }
  const auto id = [&](std::string_view key) {
    const auto value = reader.GetMetadataUint32(key);
    return value ? static_cast<std::int32_t>(*value) : -1;
  };
  v.bos = id("tokenizer.ggml.bos_token_id");
  v.eos = id("tokenizer.ggml.eos_token_id");
  v.pad = id("tokenizer.ggml.padding_token_id");
  v.unknown = id("tokenizer.ggml.unknown_token_id");
  v.add_bos = reader.GetMetadataBool("tokenizer.ggml.add_bos_token").value_or(false);
  return v;
}

std::shared_ptr<const gufo::core::GgufReader> OpenGguf(const std::string& path) {
  std::string error;
  auto reader = gufo::core::GgufReader::OpenFile(path, &error);
  if (!reader) throw std::runtime_error(error);
  return std::shared_ptr<const gufo::core::GgufReader>(std::move(reader));
}

int Vocab(const std::string& part, const std::string& gguf) {
  const auto start = Clock::now();
  const auto json = reax::gemma::VocabularyFromTokenizerJson(
      std::filesystem::path(part) / "tokenizer.json",
      std::filesystem::path(part) / "tokenizer_config.json");
  const double json_s = Seconds(start);
  const auto reader = OpenGguf(gguf);
  const auto ref = VocabularyFromGguf(*reader);
  Value out = Value::object();
  out["tokens"] = json.tokens.size();
  out["tokens_equal"] = json.tokens == ref.tokens;
  out["types_equal"] = json.types == ref.types;
  std::size_t type_diffs = 0;
  for (std::size_t i = 0; i < std::min(json.types.size(), ref.types.size()); ++i)
    type_diffs += json.types[i] != ref.types[i];
  out["type_differences"] = type_diffs;
  out["merges"] = json.merges.size();
  out["merges_equal"] = json.merges == ref.merges;
  Value ids = Value::object();
  ids["bos"] = json.bos; ids["eos"] = json.eos; ids["pad"] = json.pad; ids["unk"] = json.unknown;
  out["special_ids"] = std::move(ids);
  const bool specials = json.bos == ref.bos && json.eos == ref.eos && json.pad == ref.pad &&
                        json.unknown == ref.unknown && json.add_bos == ref.add_bos;
  out["specials_equal"] = specials;
  out["tokenizer_json_seconds"] = json_s;
  const bool ok = json.tokens == ref.tokens && json.types == ref.types &&
                  json.merges == ref.merges && specials;
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

// ---- token parity -----------------------------------------------------------------

std::string EncodeSignature(const reax::gemma::Protocol& protocol, const Value& request) {
  try {
    std::string s;
    for (const auto& seq : protocol.Encode(request, 32768)) {
      const auto put = [&](const auto& values) {
        s += '[';
        for (const auto v : values) { s += std::to_string(v); s += ','; }
        s += ']';
      };
      put(seq.layout.tokens); put(seq.layout.positions); put(seq.layout.segments);
      put(seq.layout.markers); put(seq.counts);
      for (const auto& q : seq.questions) { s += q.id; s += ';'; }
      s += '|';
    }
    return "ok:" + s;
  } catch (const std::exception& e) {
    return std::string("error:") + e.what();
  }
}

int Tokens(const std::string& part, const std::string& gguf, const std::vector<std::string>& files) {
  const auto json_tok = reax::gemma::CreateTokenizerFromPart(part);
  const auto reader = OpenGguf(gguf);
  std::string error;
  const auto gguf_tok = Tokenizer::CreateFromGguf(*reader, &error);
  if (!gguf_tok) throw std::runtime_error(error);
  const auto config = reax::common::ReadJsonFile(std::filesystem::path(part) / "decision_config.json", 1 << 22);
  const reax::gemma::Protocol a(*json_tok, config), b(*gguf_tok, config);
  std::size_t rows = 0, equal = 0, both_unsupported = 0;
  Value mismatches = Value::array();
  for (const auto& file : files) {
    std::ifstream in(file);
    if (!in) throw std::runtime_error("cannot read " + file);
    std::string line;
    while (std::getline(in, line)) {
      if (line.empty()) continue;
      const auto row = gufo::json::parse(line);
      const auto* request = row.find("request");
      if (request == nullptr) throw std::runtime_error("row without request in " + file);
      ++rows;
      const auto x = EncodeSignature(a, *request);
      const auto y = EncodeSignature(b, *request);
      if (x == y) {
        ++equal;
        if (x.starts_with("error:")) ++both_unsupported;
      } else if (mismatches.size() < 20) {
        mismatches.push_back(row.member_str("id"));
      }
    }
  }
  Value out = Value::object();
  out["rows"] = rows;
  out["identical"] = equal;
  out["identical_unsupported"] = both_unsupported;
  out["mismatch_ids"] = std::move(mismatches);
  out["ok"] = rows > 0 && equal == rows;
  std::cout << out.dump() << '\n';
  return equal == rows && rows > 0 ? 0 : 1;
}

// ---- tensors --------------------------------------------------------------------

// SHA-256 of mapped bytes, visiting page-aligned chunks in order with one
// worker so the hash is sequential, and dropping their pages afterwards.
std::string HashMapped(const void* data, std::size_t bytes) {
  gufo::crypto::Sha256Hasher hasher;
  const std::size_t page = gufo::platform::SystemPageSize();
  const auto address = reinterpret_cast<std::uintptr_t>(data);
  const auto aligned = address / page * page;
  const std::size_t lead = address - aligned;
  gufo::platform::VisitMappedChunks(
      reinterpret_cast<const void*>(aligned), lead + bytes, std::size_t{16} << 20, 1,
      [&](std::size_t, std::size_t offset, const void* chunk, std::size_t size) {
        const std::size_t skip = offset < lead ? lead - offset : 0;
        if (skip < size)
          hasher.Update(std::span(static_cast<const std::uint8_t*>(chunk) + skip, size - skip));
        return true;
      });
  return hasher.FinishHex();
}

std::string HashBytes(std::span<const std::uint8_t> bytes) {
  gufo::crypto::Sha256Hasher hasher;
  hasher.Update(bytes);
  return hasher.FinishHex();
}

float E4m3fn(std::uint8_t b) {
  const int e = (b >> 3) & 15, m = b & 7;
  float v = e == 0 ? std::ldexp(static_cast<float>(m), -9)
                   : std::ldexp(1.0F + static_cast<float>(m) / 8.0F, e - 7);
  if (e == 15 && m == 7) v = std::numeric_limits<float>::quiet_NaN();
  return (b & 128) != 0 ? -v : v;
}

// nv4_ct.Nvfp4Linear.dequant rounded to BF16 (RNE), rows [r0, r1).
void DecodeNvfp4ToBf16(const TensorRef& t, std::size_t r0, std::size_t r1, std::uint16_t* out) {
  static const float kE2m1[8] = {0.0F, 0.5F, 1.0F, 1.5F, 2.0F, 3.0F, 4.0F, 6.0F};
  static const auto kScale = [] {
    std::array<float, 256> table{};
    for (int i = 0; i < 256; ++i) table[i] = E4m3fn(static_cast<std::uint8_t>(i));
    return table;
  }();
  const float inverse = 1.0F / t.nv_weight_global_scale;
  const auto* packed = static_cast<const std::uint8_t*>(t.data);
  const auto* scales = static_cast<const std::uint8_t*>(t.nv_scales);
  const std::size_t k = t.cols;
  for (std::size_t r = r0; r < r1; ++r) {
    for (std::size_t j = 0; j < k; ++j) {
      const std::uint8_t byte = packed[r * (k / 2) + j / 2];
      const std::uint8_t code = (j % 2 == 0) ? (byte & 15) : (byte >> 4);
      const float value = kE2m1[code & 7] * ((code & 8) != 0 ? -1.0F : 1.0F);
      const float w = (value * kScale[scales[r * (k / 16) + j / 16]]) * inverse;
      const std::uint32_t u = std::bit_cast<std::uint32_t>(w);
      out[(r - r0) * k + j] = static_cast<std::uint16_t>((u + 0x7fffU + ((u >> 16) & 1U)) >> 16);
    }
  }
}

struct Expected {
  std::string type, sha256;
  std::vector<std::uint64_t> shape;
  std::uint64_t bytes{0};
};

int Tensors(const std::string& part_dir, const std::string& which, const std::string& manifest_path,
            std::size_t threads, std::size_t limit, bool only_listed) {
  PeakSampler sampler;
  const auto memory_before = ReadMemory();
  const auto part = which == "utopia" ? reax::gemma::GemmaPart::kUtopia : reax::gemma::GemmaPart::kKarpo;
  // A C1 GGUF manifest ({"tensors": [{name, type, shape (ne0 first), bytes,
  // sha256}]}), or with the prefix "o2:" O2's Karpo converter receipt, whose
  // 410 projection records carry the BF16 SHA-256 of the dequantized weight.
  std::map<std::string, Expected> expected;
  const bool o2 = manifest_path.starts_with("o2:");
  {
    const auto manifest = reax::common::ReadJsonFile(o2 ? manifest_path.substr(3) : manifest_path,
                                                     std::size_t{64} << 20);
    if (o2) {
      for (const auto& t : manifest.find("tensors")->find("projections")->items()) {
        Expected e;
        e.type = "BF16";
        e.sha256 = t.member_str("bf16_sha256");
        const auto& shape = t.find("shape")->items();
        e.shape = {shape[1].as_size(), shape[0].as_size()};
        e.bytes = e.shape[0] * e.shape[1] * 2;
        expected[t.member_str("gguf")] = e;
      }
    } else {
      for (const auto& t : manifest.find("tensors")->items()) {
        Expected e;
        e.type = t.member_str("type");
        e.sha256 = t.member_str("sha256");
        e.bytes = t.member_size("bytes");
        for (const auto& d : t.find("shape")->items()) e.shape.push_back(d.as_size());
        expected[t.member_str("name")] = e;
      }
    }
  }
  const auto open_start = Clock::now();
  reax::gemma::PartOptions options;
  options.threads = threads;
  const auto source = reax::gemma::OpenPartSource(part_dir, part, options);
  const double open_s = Seconds(open_start);
  const auto& w = source->Weights();

  struct Item {
    std::string name, type;
    std::vector<std::uint64_t> shape;
    const TensorRef* ref{nullptr};
    std::vector<std::uint8_t> host;  // small host-side tensors
  };
  std::vector<Item> items;
  const auto type_name = [](const TensorRef& t) -> std::string {
    if (t.nv_scales != nullptr) return "BF16";  // decoded for comparison
    return std::string(gufo::core::ToString(t.type));
  };
  const auto add = [&](const TensorRef& t) {
    if (t.empty()) return;
    // GGUF shapes list ne0 first and omit trailing unit dimensions.
    std::vector<std::uint64_t> shape{t.cols};
    if (t.rows != 1) shape.push_back(t.rows);
    items.push_back({std::string(t.name), type_name(t), std::move(shape), &t, {}});
  };
  const auto add_host = [&](std::string name, std::vector<std::uint64_t> shape, const void* data,
                            std::size_t bytes) {
    Item item{std::move(name), "F32", std::move(shape), nullptr, {}};
    item.host.assign(static_cast<const std::uint8_t*>(data), static_cast<const std::uint8_t*>(data) + bytes);
    items.push_back(std::move(item));
  };
  add(w.token_embd);
  add(w.output_norm);
  add_host("rope_freqs.weight", {w.rope_factors.values.size()}, w.rope_factors.values.data(),
           w.rope_factors.values.size() * sizeof(float));
  const auto readout = source->Readout();
  add_host("reax.readout.weight", {5376, 255}, readout.data(), readout.size_bytes());
  for (std::size_t l = 0; l < w.layers.size(); ++l) {
    const auto& L = w.layers[l];
    for (const TensorRef* t : {&L.attn_norm, &L.attn_q, &L.attn_k, &L.attn_v, &L.attn_q_norm,
                               &L.attn_k_norm, &L.attn_output, &L.post_attn_norm, &L.ffn_norm,
                               &L.ffn_gate, &L.ffn_up, &L.ffn_down, &L.post_ffn_norm})
      add(*t);
    add_host("blk." + std::to_string(l) + ".layer_output_scale.weight", {1}, &L.output_scale, 4);
  }
  // With an O2 receipt, or a partial manifest, only the named tensors are
  // produced and compared; the rest are reported as not checked.
  std::size_t not_checked = 0;
  if (only_listed) {
    const auto before = items.size();
    std::erase_if(items, [&](const Item& item) { return !expected.contains(item.name); });
    not_checked = before - items.size();
  }
  if (limit != 0 && limit < items.size()) items.resize(limit);

  std::size_t matched = 0, compared = 0, derived = 0, packed = 0;
  double materialize_s = 0.0, decode_s = 0.0, hash_wait_s = 0.0;
  std::uint64_t materialized_bytes = 0;
  Value mismatches = Value::array();
  std::vector<std::string> seen;
  const auto all_start = Clock::now();
  // Hash the previous buffer while the next tensor materializes.
  std::vector<std::uint8_t> buffers[2];
  std::future<std::string> pending;
  std::size_t pending_index = 0;
  const auto check = [&](std::size_t index, const std::string& digest) {
    const auto& item = items[index];
    const auto found = expected.find(item.name);
    ++compared;
    std::string why;
    if (found == expected.end()) why = "absent from manifest";
    else if (found->second.type != item.type) why = "type " + item.type + " != " + found->second.type;
    else if (found->second.shape != item.shape) why = "shape differs";
    else if (found->second.sha256 != digest) why = "sha256 differs";
    if (why.empty()) {
      ++matched;
    } else if (mismatches.size() < 30) {
      Value m = Value::object();
      m["name"] = item.name;
      m["why"] = why;
      mismatches.push_back(std::move(m));
    }
    seen.push_back(item.name);
  };
  const auto flush = [&] {
    if (pending.valid()) {
      const auto wait = Clock::now();
      check(pending_index, pending.get());
      hash_wait_s += Seconds(wait);
    }
  };
  for (std::size_t i = 0; i < items.size(); ++i) {
    const auto& item = items[i];
    if (item.ref == nullptr) {
      flush();
      check(i, HashBytes(item.host));
      continue;
    }
    const TensorRef& t = *item.ref;
    if (t.nv_scales != nullptr) {
      // Packed Karpo projection: decode on the host, all threads, while the
      // previous tensor hashes from the other buffer.
      ++packed;
      auto& buffer = buffers[i % 2];
      buffer.resize(std::size_t{t.rows} * t.cols * 2);
      const auto start = Clock::now();
      {
        const std::size_t workers = std::max<std::size_t>(1, threads);
        std::vector<std::jthread> pool;
        for (std::size_t k = 0; k < workers; ++k) {
          const std::size_t r0 = t.rows * k / workers, r1 = t.rows * (k + 1) / workers;
          pool.emplace_back([&, r0, r1] {
            DecodeNvfp4ToBf16(t, r0, r1, reinterpret_cast<std::uint16_t*>(buffer.data()) + r0 * t.cols);
          });
        }
      }
      decode_s += Seconds(start);
      // Drop this tensor's mapped pages (test-side hygiene; the file stays cached).
      const auto release = [](const void* data, std::size_t bytes) {
        const std::size_t page = gufo::platform::SystemPageSize();
        const auto begin = (reinterpret_cast<std::uintptr_t>(data) + page - 1) / page * page;
        const auto end = (reinterpret_cast<std::uintptr_t>(data) + bytes) / page * page;
        if (end > begin) (void)::madvise(reinterpret_cast<void*>(begin), end - begin, MADV_DONTNEED);
      };
      release(t.data, std::size_t{t.rows} * t.cols / 2);
      release(t.nv_scales, std::size_t{t.rows} * t.cols / 16);
      flush();
      pending = std::async(std::launch::async, [&buffer] { return HashBytes(buffer); });
      pending_index = i;
      continue;
    }
    if (!reax::gemma::WeightSource::IsDerived(t)) {
      flush();
      check(i, HashMapped(t.data, t.SizeBytes()));  // passthrough (embedding)
      continue;
    }
    ++derived;
    auto& buffer = buffers[i % 2];
    // The other buffer may still be hashing; this one is free.
    buffer.resize(t.SizeBytes());
    const auto start = Clock::now();
    source->Materialize(t, buffer);
    materialize_s += Seconds(start);
    materialized_bytes += t.SizeBytes();
    flush();
    pending = std::async(std::launch::async, [&buffer] { return HashBytes(buffer); });
    pending_index = i;
  }
  flush();
  const double all_s = Seconds(all_start);
  std::size_t missing = 0;
  if (limit == 0 && !only_listed) {
    std::sort(seen.begin(), seen.end());
    for (const auto& [name, e] : expected)
      if (!std::binary_search(seen.begin(), seen.end(), name)) {
        ++missing;
        if (mismatches.size() < 30) {
          Value m = Value::object();
          m["name"] = name;
          m["why"] = "not produced";
          mismatches.push_back(std::move(m));
        }
      }
  }
  Value out = Value::object();
  out["part"] = which;
  out["manifest_tensors"] = expected.size();
  out["produced"] = items.size();
  out["compared"] = compared;
  out["matched"] = matched;
  out["missing"] = missing;
  out["not_checked"] = not_checked;
  out["derived_tensors"] = derived;
  out["packed_projections_decoded"] = packed;
  out["mismatches"] = std::move(mismatches);
  out["threads"] = threads;
  out["open_seconds"] = open_s;
  out["materialize_seconds"] = materialize_s;
  out["materialized_bytes"] = static_cast<double>(materialized_bytes);
  out["decode_seconds"] = decode_s;
  out["hash_wait_seconds"] = hash_wait_s;
  out["total_seconds"] = all_s;
  out["rss_anon_mib_before"] = static_cast<double>(memory_before.rss_anon_kib) / 1024.0;
  out["memory"] = sampler.Report();
  const bool ok = matched == compared && missing == 0 && compared > 0;
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

// ---- sources: part directory vs the converted GGUF (dev route) ----------------

int Sources(const std::string& part_dir, const std::string& gguf, const std::string& which) {
  const auto part = which == "utopia" ? reax::gemma::GemmaPart::kUtopia : reax::gemma::GemmaPart::kKarpo;
  const auto st = reax::gemma::OpenPartSource(part_dir, part);
  const auto gg = reax::gemma::OpenGgufSource(OpenGguf(gguf), part);
  const auto& a = st->Weights();
  const auto& b = gg->Weights();
  std::vector<std::string> diffs;
  const auto diff = [&](bool equal, const std::string& what) {
    if (!equal) diffs.push_back(what);
  };
  const auto& x = a.config;
  const auto& y = b.config;
  diff(x.num_layers == y.num_layers, "num_layers");
  diff(x.hidden_size == y.hidden_size, "hidden_size");
  diff(x.ffn_size == y.ffn_size, "ffn_size");
  diff(x.context_length == y.context_length, "context_length");
  diff(std::bit_cast<std::uint32_t>(x.rms_eps) == std::bit_cast<std::uint32_t>(y.rms_eps), "rms_eps");
  diff(x.num_heads == y.num_heads, "num_heads");
  diff(x.kv_heads == y.kv_heads, "kv_heads");
  diff(x.sliding == y.sliding, "sliding");
  diff(x.head_dim_global == y.head_dim_global, "head_dim_global");
  diff(x.head_dim_sliding == y.head_dim_sliding, "head_dim_sliding");
  diff(x.rope_dim_global == y.rope_dim_global, "rope_dim_global");
  diff(x.rope_dim_sliding == y.rope_dim_sliding, "rope_dim_sliding");
  diff(x.rope_theta_global == y.rope_theta_global, "rope_theta_global");
  diff(x.rope_theta_sliding == y.rope_theta_sliding, "rope_theta_sliding");
  diff(x.sliding_window == y.sliding_window, "sliding_window");
  diff(x.final_logit_softcap == y.final_logit_softcap, "final_logit_softcap");
  diff(x.num_experts == y.num_experts && x.experts_used == y.experts_used &&
           x.expert_ffn_size == y.expert_ffn_size, "experts");
  diff(x.target_hidden_size == y.target_hidden_size && x.shared_kv_layers == y.shared_kv_layers,
       "draft fields");
  diff(a.vocab_size == b.vocab_size, "vocab_size");
  diff(a.rope_factors.values == b.rope_factors.values, "rope_factors");
  diff(a.TiedOutput() == b.TiedOutput(), "tied output");
  const auto same = [&](const TensorRef& t, const TensorRef& u, bool compare_type) {
    if (t.empty() != u.empty()) return t.empty() ? std::string("absent in part") : std::string("absent in gguf");
    if (t.empty()) return std::string();
    if (t.name != u.name) return "name " + std::string(t.name) + " vs " + std::string(u.name);
    if (t.rows != u.rows || t.cols != u.cols) return "shape " + std::string(t.name);
    if (compare_type && t.type != u.type) return "type " + std::string(t.name);
    return std::string();
  };
  std::size_t tensors = 0, packed = 0;
  const auto check = [&](const TensorRef& t, const TensorRef& u) {
    ++tensors;
    const bool is_packed = t.nv_scales != nullptr;
    packed += is_packed;
    const auto why = same(t, u, !is_packed);
    if (!why.empty()) diffs.push_back(why);
  };
  check(a.token_embd, b.token_embd);
  check(a.output, b.output);
  check(a.output_norm, b.output_norm);
  diff(a.layers.size() == b.layers.size(), "layer count");
  for (std::size_t l = 0; l < std::min(a.layers.size(), b.layers.size()); ++l) {
    const auto& L = a.layers[l];
    const auto& M = b.layers[l];
    check(L.attn_norm, M.attn_norm); check(L.attn_q, M.attn_q); check(L.attn_k, M.attn_k);
    check(L.attn_v, M.attn_v); check(L.attn_q_norm, M.attn_q_norm); check(L.attn_k_norm, M.attn_k_norm);
    check(L.attn_output, M.attn_output); check(L.post_attn_norm, M.post_attn_norm);
    check(L.ffn_norm, M.ffn_norm); check(L.ffn_gate, M.ffn_gate); check(L.ffn_up, M.ffn_up);
    check(L.ffn_down, M.ffn_down); check(L.post_ffn_norm, M.post_ffn_norm);
    check(L.router, M.router); check(L.gate_up_exps, M.gate_up_exps);
    diff(std::bit_cast<std::uint32_t>(L.output_scale) == std::bit_cast<std::uint32_t>(M.output_scale),
         "output_scale layer " + std::to_string(l));
  }
  const auto ra = st->Readout();
  const auto rb = gg->Readout();
  diff(ra.size() == rb.size() && std::memcmp(ra.data(), rb.data(), ra.size_bytes()) == 0, "readout");
  // The decision sidecar and the precision policy, through both routes.
  const auto decision = reax::common::ReadJsonFile(std::filesystem::path(part_dir) / "decision_config.json", 1 << 22);
  const auto run = [&](const char* what, auto&& f) {
    try { f(); return std::string("ok"); } catch (const std::exception& e) { return std::string(what) + ": " + e.what(); }
  };
  Value hooks = Value::object();
  hooks["part_decision_config"] = run("part", [&] { st->ValidateDecisionConfig(decision); });
  hooks["gguf_decision_config"] = run("gguf", [&] { gg->ValidateDecisionConfig(decision); });
  const auto good = part == reax::gemma::GemmaPart::kUtopia ? reax::gemma::ArtifactPrecision::kQ8Candidate
                                                         : reax::gemma::ArtifactPrecision::kReference16;
  const auto bad = part == reax::gemma::GemmaPart::kUtopia ? reax::gemma::ArtifactPrecision::kReference16
                                                        : reax::gemma::ArtifactPrecision::kQ8Candidate;
  hooks["part_precision_accepts"] = run("part", [&] { st->ValidatePrecision(good); });
  hooks["part_precision_rejects_other"] = run("part", [&] { st->ValidatePrecision(bad); }) != "ok";
  // A tampered decision config must be rejected by the part route.
  auto tampered = decision;
  bool tamper_rejected = false;
  if (auto* codes = tampered.find("codes"); codes != nullptr && codes->is_array() && codes->size() > 0) {
    std::vector<Value> items(codes->items().begin(), codes->items().end());
    std::swap(items.front(), items.back());
    Value swapped = Value::array();
    for (auto& v : items) swapped.push_back(std::move(v));
    tampered["codes"] = std::move(swapped);
    tamper_rejected = run("part", [&] { st->ValidateDecisionConfig(tampered); }) != "ok";
  }
  hooks["part_rejects_tampered_codes"] = tamper_rejected;
  Value list = Value::array();
  for (const auto& d : diffs) list.push_back(d);
  Value out = Value::object();
  out["part"] = which;
  out["tensor_refs_compared"] = tensors;
  out["packed_refs"] = packed;
  out["differences"] = std::move(list);
  out["hooks"] = hooks;
  out["part_describe"] = st->Describe();
  const bool ok = diffs.empty() && hooks["part_decision_config"].str() == "ok" &&
                  hooks["gguf_decision_config"].str() == "ok" &&
                  hooks["part_precision_accepts"].str() == "ok" &&
                  hooks["part_precision_rejects_other"].as_bool() && tamper_rejected;
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

}  // namespace

int main(int argc, char** argv) {
  try {
    const std::vector<std::string> args(argv + 1, argv + argc);
    if (args.size() == 1 && args[0] == "q8-selftest") return Q8SelfTest();
    if (!args.empty() && args[0] == "release" && args.size() <= 2)
      return Release(args.size() == 2 ? args[1] : std::string());
    if (args.size() == 3 && args[0] == "vocab") return Vocab(args[1], args[2]);
    if (args.size() == 4 && args[0] == "sources") return Sources(args[1], args[2], args[3]);
    if (args.size() >= 4 && args[0] == "tokens")
      return Tokens(args[1], args[2], std::vector<std::string>(args.begin() + 3, args.end()));
    if (args.size() >= 4 && args[0] == "tensors") {
      std::size_t threads = std::max<std::size_t>(1, std::thread::hardware_concurrency());
      std::size_t limit = 0;
      bool only_listed = args[3].starts_with("o2:");
      for (std::size_t i = 4; i < args.size(); ++i) {
        if (args[i] == "--threads" && i + 1 < args.size()) threads = std::stoul(args[++i]);
        else if (args[i] == "--limit" && i + 1 < args.size()) limit = std::stoul(args[++i]);
        else if (args[i] == "--only-listed") only_listed = true;
        else throw std::invalid_argument("unknown option " + args[i]);
      }
      return Tensors(args[1], args[2], args[3], threads, limit, only_listed);
    }
    std::cerr << "usage: loader_gemma_test q8-selftest | release ROOT | vocab PART GGUF | sources PART GGUF utopia|karpo | tokens PART GGUF JSONL... |"
                 " tensors PART utopia|karpo MANIFEST|o2:RECEIPT [--threads N] [--limit K] [--only-listed]\n";
    return 2;
  } catch (const std::exception& e) {
    std::cerr << "loader_gemma_test: " << e.what() << '\n';
    return 1;
  }
}
