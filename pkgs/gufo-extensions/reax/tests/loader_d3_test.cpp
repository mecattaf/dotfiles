// SPDX-License-Identifier: MIT
// L2 CPU test of the D3-Ultra release-route loader (no GPU). Subcommands:
//   selftest SCRATCH_DIR [PART_DIR]
//       the value-head regrouping against the converter's native layout,
//       the converter's FP32 exp, and that malformed or mismatched safetensors
//       (header length, offsets past the end, byte lengths, overflowing
//       shapes, traversal in an index, and with PART_DIR a wrong tensor shape
//       in a part directory) are refused. Writes small files under SCRATCH_DIR
//       only. Without PART_DIR the part-directory case is left out.
//   release [ROOT]
//       opens the D3-Ultra part of a REAX-1.4 release at ROOT (CPU only, no
//       weight payload read) and checks it is a 100,000-token decision source.
//       Exit status 77 (ctest: skipped) when ROOT is empty.
//   tensors PART_DIR MANIFEST.json [--threads N] [--repeat] [--gguf GGUF]
//       streams every tensor the part source produces, one at a time, and
//       compares name, type, shape, size and SHA-256 with C1's manifest of the
//       qualified Q8 GGUF. --repeat materializes each derived tensor a second
//       time from the page cache and reports that time separately (the CPU
//       cost without the file system). --gguf checks the dev route
//       (OpenGgufSource over GGUF) against the same manifest instead.
//   tokens PART_DIR GGUF REQUESTS.jsonl...
//       the tokenizer built from tokenizer.json against the GGUF tokenizer:
//       the whole vocabulary and special tokens, the 255 answer codes, the
//       decision contract, and reax::d3::Encode on every request row (prompt,
//       ids and state boundary of every question row, or the same error).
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
#include <string>
#include <thread>
#include <vector>

#include "common/safetensors_files.hpp"
#include "d3/protocol.hpp"
#include "d3/source.hpp"

namespace {

using reax::Value;
using reax::d3::SourceTensor;
using reax::d3::WeightSource;
using Clock = std::chrono::steady_clock;

double Seconds(Clock::time_point since) {
  return std::chrono::duration<double>(Clock::now() - since).count();
}

// ---- process memory (test only) ----------------------------------------------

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
    std::uint64_t* field = key == "RssAnon"   ? &m.rss_anon_kib
                           : key == "RssFile" ? &m.rss_file_kib
                           : key == "VmHWM"   ? &m.hwm_kib
                                              : nullptr;
    if (field != nullptr) *field = std::stoull(line.substr(colon + 1));
  }
  return m;
}
class PeakSampler {
 public:
  PeakSampler()
      : thread_([this](std::stop_token stop) {
          while (!stop.stop_requested()) {
            const auto m = ReadMemory();
            anon_ = std::max<std::uint64_t>(anon_, m.rss_anon_kib);
            file_ = std::max<std::uint64_t>(file_, m.rss_file_kib);
            total_ = std::max<std::uint64_t>(total_, m.rss_anon_kib + m.rss_file_kib);
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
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

std::string HashBytes(std::span<const std::uint8_t> bytes) {
  gufo::crypto::Sha256Hasher hasher;
  hasher.Update(bytes);
  return hasher.FinishHex();
}

// SHA-256 of mapped bytes in order with one worker, dropping their pages.
std::string HashMapped(const void* data, std::size_t bytes) {
  gufo::crypto::Sha256Hasher hasher;
  const std::size_t page = gufo::platform::SystemPageSize();
  const auto address = reinterpret_cast<std::uintptr_t>(data);
  const auto aligned = address / page * page;
  const std::size_t lead = address - aligned;
  gufo::platform::VisitMappedChunks(
      reinterpret_cast<const void*>(aligned), lead + bytes, std::size_t{16} << 20U, 1,
      [&](std::size_t, std::size_t offset, const void* chunk, std::size_t size) {
        const std::size_t skip = offset < lead ? lead - offset : 0;
        const std::size_t end = std::min(size, lead + bytes - offset);
        if (skip < end)
          hasher.Update(std::span(static_cast<const std::uint8_t*>(chunk) + skip, end - skip));
        return true;
      });
  return hasher.FinishHex();
}

// ---- selftest --------------------------------------------------------------------

// preparation/reference/native-layout.json native_head_to_hf_head.
constexpr int kNativeToHf[48] = {0,  3,  6,  9,  12, 15, 18, 21, 24, 27, 30, 33, 36, 39, 42, 45,
                                 1,  4,  7,  10, 13, 16, 19, 22, 25, 28, 31, 34, 37, 40, 43, 46,
                                 2,  5,  8,  11, 14, 17, 20, 23, 26, 29, 32, 35, 38, 41, 44, 47};

void WriteFile(const std::filesystem::path& path, const std::string& bytes) {
  std::ofstream out(path, std::ios::binary | std::ios::trunc);
  out.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
  if (!out) throw std::runtime_error("cannot write " + path.string());
}

std::string Safetensors(const std::string& header, std::size_t payload, std::uint64_t length = 0) {
  std::string out(8, '\0');
  const std::uint64_t n = length != 0 ? length : header.size();
  std::memcpy(out.data(), &n, 8);
  out += header;
  out.append(payload, '\0');
  return out;
}

// Runs `open` and returns the exception text, or "" when nothing was thrown.
template <class F>
std::string Refusal(F&& open) {
  try {
    open();
  } catch (const std::exception& e) {
    return e.what();
  }
  return "";
}

int SelfTest(const std::filesystem::path& scratch, const std::filesystem::path& part) {
  Value out = Value::object();
  bool ok = true;
  const auto expect = [&](const char* key, bool value) {
    out[key] = value;
    ok = ok && value;
  };
  bool heads = true;
  std::vector<bool> seen(48, false);
  for (std::size_t n = 0; n < 48; ++n) {
    heads = heads && reax::d3::HfValueHead(n) == static_cast<std::size_t>(kNativeToHf[n]) &&
            reax::d3::NativeValueHead(reax::d3::HfValueHead(n)) == n;
    seen[reax::d3::HfValueHead(n)] = true;
  }
  expect("value_heads_match_native_layout", heads && std::ranges::all_of(seen, [](bool b) { return b; }));
  // torch 2.13 values (also checked when a part source opens), glibc differs.
  const std::pair<float, std::uint32_t> known[] = {{-3.921875F, 0xbca23bd8U}, {3.5625F, 0xc20d013eU}};
  bool exp_ok = true, libm_differs = true;
  for (const auto& [x, bits] : known) {
    exp_ok = exp_ok && std::bit_cast<std::uint32_t>(reax::d3::NegatedTorchExp(x)) == bits;
    libm_differs = libm_differs && std::bit_cast<std::uint32_t>(-std::exp(x)) != bits;
  }
  expect("converter_exp", exp_ok);
  out["glibc_exp_differs_on_known_values"] = libm_differs;

  std::filesystem::create_directories(scratch);
  Value refusals = Value::object();
  const auto refused = [&](const char* key, const std::string& message) {
    refusals[key] = message;
    ok = ok && !message.empty();
  };
  const std::string good = R"({"t":{"dtype":"BF16","shape":[2,2],"data_offsets":[0,8]}})";
  WriteFile(scratch / "good.safetensors", Safetensors(good, 8));
  expect("good_file_opens",
         Refusal([&] { reax::common::SafetensorsFiles(scratch, {"good.safetensors"}); }).empty());
  WriteFile(scratch / "length.safetensors", Safetensors(good, 8, std::uint64_t{1} << 40U));
  refused("header_length_above_limit",
          Refusal([&] { reax::common::SafetensorsFiles(scratch, {"length.safetensors"}); }));
  WriteFile(scratch / "short.safetensors", Safetensors(good, 8, std::uint64_t{1} << 20U));
  refused("header_length_past_end",
          Refusal([&] { reax::common::SafetensorsFiles(scratch, {"short.safetensors"}); }));
  WriteFile(scratch / "offsets.safetensors",
            Safetensors(R"({"t":{"dtype":"BF16","shape":[2,2],"data_offsets":[0,4096]}})", 8));
  refused("offsets_past_end",
          Refusal([&] { reax::common::SafetensorsFiles(scratch, {"offsets.safetensors"}); }));
  WriteFile(scratch / "bytes.safetensors",
            Safetensors(R"({"t":{"dtype":"BF16","shape":[2,3],"data_offsets":[0,8]}})", 8));
  refused("byte_length_differs",
          Refusal([&] { reax::common::SafetensorsFiles(scratch, {"bytes.safetensors"}); }));
  WriteFile(scratch / "overflow.safetensors",
            Safetensors(R"({"t":{"dtype":"F32","shape":[4294967296,4294967296,16],"data_offsets":[0,8]}})", 8));
  refused("shape_overflow",
          Refusal([&] { reax::common::SafetensorsFiles(scratch, {"overflow.safetensors"}); }));
  WriteFile(scratch / "json.safetensors", Safetensors("{not json", 8));
  refused("header_not_json",
          Refusal([&] { reax::common::SafetensorsFiles(scratch, {"json.safetensors"}); }));
  const auto traversal = scratch / "traversal";
  std::filesystem::create_directories(traversal);
  WriteFile(traversal / "model.safetensors.index.json",
            R"({"weight_map":{"t":"../good.safetensors"}})");
  refused("index_traversal",
          Refusal([&] { (void)reax::common::SafetensorsFiles::FromIndex(traversal); }));
  if (!part.empty()) {
  // A part directory whose embedding has the wrong shape: the real config,
  // decision config and readout, then one tiny shard.
  const auto fake = scratch / "part-d3u";
  std::filesystem::create_directories(fake);
  for (const char* name : {"config.json", "decision_config.json", "readout.safetensors"})
    std::filesystem::copy_file(part / name, fake / name,
                               std::filesystem::copy_options::overwrite_existing);
  WriteFile(fake / "model-00001-of-00001.safetensors",
            Safetensors(R"({"language_model.embed_tokens.weight":{"dtype":"BF16","shape":[2,2],"data_offsets":[0,8]}})", 8));
  WriteFile(fake / "model.safetensors.index.json",
            R"({"weight_map":{"language_model.embed_tokens.weight":"model-00001-of-00001.safetensors"}})");
  const auto shape = Refusal([&] { (void)reax::d3::OpenPartSource(fake); });
  refused("part_tensor_shape", shape);
  expect("part_tensor_shape_names_tensor",
         shape.find("language_model.embed_tokens.weight") != std::string::npos);
  }
  out["refusals"] = std::move(refusals);
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

// ---- release ----------------------------------------------------------------

int Release(const std::string& root) {
  if (root.empty()) {
    std::cout << "no model root (REAX_TEST_MODEL_ROOT); skipping\n";
    return 77;
  }
  const auto source = reax::d3::OpenPartSource(std::filesystem::path(root) / "part-d3u");
  Value out = Value::object();
  out["tensors"] = static_cast<double>(source->Tensors().size());
  const bool ok = !source->Tensors().empty() && !source->Readout().empty();
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

// ---- tensors -----------------------------------------------------------------------

struct Expected {
  std::string type, sha256;
  std::vector<std::uint64_t> shape;
  std::uint64_t bytes{0};
};

int Tensors(const std::string& part_dir, const std::string& manifest_path, std::size_t threads,
            bool repeat, const std::string& gguf) {
  PeakSampler sampler;
  const auto memory_before = ReadMemory();
  std::map<std::string, Expected> expected;
  {
    const auto manifest = reax::common::ReadJsonFile(manifest_path, std::size_t{64} << 20U);
    for (const auto& t : manifest.find("tensors")->items()) {
      Expected e;
      e.type = t.member_str("type");
      e.sha256 = t.member_str("sha256");
      e.bytes = t.member_size("bytes");
      for (const auto& d : t.find("shape")->items()) e.shape.push_back(d.as_size());
      expected[t.member_str("name")] = e;
    }
  }
  const auto open_start = Clock::now();
  std::unique_ptr<WeightSource> source;
  if (gguf.empty()) {
    reax::d3::PartOptions options;
    options.threads = threads;
    source = reax::d3::OpenPartSource(part_dir, options);
  } else {
    std::string error;
    auto reader = gufo::core::GgufReader::OpenFile(gguf, &error);
    if (!reader) throw std::runtime_error(error);
    source = reax::d3::OpenGgufSource(std::shared_ptr<const gufo::core::GgufReader>(std::move(reader)),
                                      reax::d3::ArtifactPrecision::kQ8Candidate);
  }
  const double open_s = Seconds(open_start);
  const auto memory_open = ReadMemory();

  std::size_t matched = 0, compared = 0, derived = 0, verbatim = 0;
  double materialize_s = 0.0, warm_s = 0.0, hash_wait_s = 0.0, verbatim_s = 0.0;
  std::uint64_t materialized_bytes = 0;
  std::map<std::string, double> seconds_by_type;
  Value mismatches = Value::array();
  std::vector<std::string> seen;
  const auto check = [&](const SourceTensor& t, const std::string& digest) {
    ++compared;
    const auto found = expected.find(t.name);
    std::string why;
    if (found == expected.end()) why = "absent from manifest";
    else if (found->second.type != gufo::core::ToString(t.type)) why = "type differs";
    else if (found->second.shape != t.dimensions) why = "shape differs";
    else if (found->second.bytes != t.size_bytes) why = "size differs";
    else if (found->second.sha256 != digest) why = "sha256 differs";
    if (why.empty()) {
      ++matched;
    } else if (mismatches.size() < 40) {
      Value m = Value::object();
      m["name"] = t.name;
      m["why"] = why;
      mismatches.push_back(std::move(m));
    }
    seen.push_back(t.name);
  };
  std::vector<std::uint8_t> buffers[2];
  std::future<std::string> pending;
  const SourceTensor* pending_tensor = nullptr;
  const auto flush = [&] {
    if (pending.valid()) {
      const auto wait = Clock::now();
      check(*pending_tensor, pending.get());
      hash_wait_s += Seconds(wait);
    }
  };
  const auto all_start = Clock::now();
  std::size_t index = 0;
  for (const auto& t : source->Tensors()) {
    if (t.mapped != nullptr) {
      // Verbatim: the engine uploads these from the mapping (CopyMapped).
      ++verbatim;
      flush();
      const auto start = Clock::now();
      const auto digest = HashMapped(t.mapped, t.size_bytes);
      verbatim_s += Seconds(start);
      if (t.size_bytes <= (std::size_t{64} << 20U)) {
        // Small ones also through Materialize, which must give the same bytes.
        std::vector<std::uint8_t> copy(t.size_bytes);
        source->Materialize(t, copy);
        if (HashBytes(copy) != digest) {
          Value m = Value::object();
          m["name"] = t.name;
          m["why"] = "Materialize differs from the mapped bytes";
          mismatches.push_back(std::move(m));
          ++compared;
          continue;
        }
      }
      check(t, digest);
      continue;
    }
    ++derived;
    auto& buffer = buffers[index++ % 2];
    buffer.resize(t.size_bytes);
    auto start = Clock::now();
    source->Materialize(t, buffer);
    const double took = Seconds(start);
    materialize_s += took;
    seconds_by_type[std::string(gufo::core::ToString(t.type))] += took;
    materialized_bytes += t.size_bytes;
    if (repeat) {
      start = Clock::now();
      source->Materialize(t, buffer);
      warm_s += Seconds(start);
    }
    flush();
    pending = std::async(std::launch::async, [&buffer] { return HashBytes(buffer); });
    pending_tensor = &t;
  }
  flush();
  const double all_s = Seconds(all_start);
  std::size_t missing = 0;
  std::sort(seen.begin(), seen.end());
  for (const auto& [name, e] : expected)
    if (!std::binary_search(seen.begin(), seen.end(), name)) {
      ++missing;
      if (mismatches.size() < 40) {
        Value m = Value::object();
        m["name"] = name;
        m["why"] = "not produced";
        mismatches.push_back(std::move(m));
      }
    }
  Value out = Value::object();
  out["route"] = gguf.empty() ? "part" : "gguf";
  out["source"] = source->Describe();
  out["manifest_tensors"] = expected.size();
  out["produced"] = source->Tensors().size();
  out["compared"] = compared;
  out["matched"] = matched;
  out["missing"] = missing;
  out["derived_tensors"] = derived;
  out["verbatim_tensors"] = verbatim;
  out["mismatches"] = std::move(mismatches);
  out["threads"] = threads;
  out["open_seconds"] = open_s;
  out["materialize_seconds"] = materialize_s;
  Value by_type = Value::object();
  for (const auto& [type, s] : seconds_by_type) by_type[type] = s;
  out["materialize_seconds_by_output_type"] = std::move(by_type);
  if (repeat) out["materialize_seconds_warm_repeat"] = warm_s;
  out["materialized_bytes"] = static_cast<double>(materialized_bytes);
  out["verbatim_hash_seconds"] = verbatim_s;
  out["hash_wait_seconds"] = hash_wait_s;
  out["total_seconds"] = all_s;
  out["rss_anon_mib_before"] = static_cast<double>(memory_before.rss_anon_kib) / 1024.0;
  out["rss_mib_after_open"] =
      static_cast<double>(memory_open.rss_anon_kib + memory_open.rss_file_kib) / 1024.0;
  out["memory"] = sampler.Report();
  const bool ok = matched == compared && missing == 0 && compared == expected.size();
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

// ---- tokens -------------------------------------------------------------------------

std::string EncodeSignature(const Value& request, const gufo::tokenization::QwenTokenizer& tokenizer,
                            const std::vector<std::string>& codes, std::size_t* tokens) {
  try {
    std::string s;
    *tokens = 0;
    for (const auto& row : reax::d3::Encode(request, tokenizer, codes, 100000000)) {
      s += row.question.id;
      s += '\x1f';
      s += row.prompt;
      s += '\x1f';
      for (const auto id : row.ids) {
        s += std::to_string(id);
        s += ',';
      }
      s += '\x1f';
      s += std::to_string(row.state_end);
      s += '\x1e';
      *tokens += row.ids.size();
    }
    return "ok:" + s;
  } catch (const std::exception& e) {
    return std::string("error:") + e.what();
  }
}

int Tokens(const std::string& part_dir, const std::string& gguf,
           const std::vector<std::string>& files) {
  PeakSampler sampler;
  auto start = Clock::now();
  const auto part = reax::d3::OpenPartSource(part_dir);
  const auto json_tok = part->CreateTokenizer();
  const double json_s = Seconds(start);
  std::string error;
  auto reader = gufo::core::GgufReader::OpenFile(gguf, &error);
  if (!reader) throw std::runtime_error(error);
  const auto dev = reax::d3::OpenGgufSource(
      std::shared_ptr<const gufo::core::GgufReader>(std::move(reader)),
      reax::d3::ArtifactPrecision::kQ8Candidate);
  start = Clock::now();
  const auto gguf_tok = dev->CreateTokenizer();
  const double gguf_s = Seconds(start);

  Value out = Value::object();
  bool ok = true;
  const auto expect = [&](const char* key, bool value) {
    out[key] = value;
    ok = ok && value;
  };
  // Decision contract: part decision_config.json against the GGUF metadata.
  const auto& a = part->Contract();
  const auto& b = dev->Contract();
  expect("contract_codes_equal", a.codes == b.codes);
  expect("contract_token_ids_equal", a.token_ids == b.token_ids);
  expect("contract_temperatures_equal",
         a.temperature_bounds == b.temperature_bounds && a.temperatures.size() == b.temperatures.size() &&
             std::equal(a.temperatures.begin(), a.temperatures.end(), b.temperatures.begin(),
                        [](double x, double y) { return std::abs(x - y) <= 1e-6; }));
  // Vocabulary: every id decodes to the same bytes; same special tokens.
  expect("vocab_size_equal", json_tok->GetVocabSize() == gguf_tok->GetVocabSize());
  out["vocab_size"] = json_tok->GetVocabSize();
  std::size_t decode_diffs = 0, special_diffs = 0;
  for (std::uint32_t id = 0; id < std::min(json_tok->GetVocabSize(), gguf_tok->GetVocabSize()); ++id) {
    decode_diffs += json_tok->DecodeTokenCopy(id) != gguf_tok->DecodeTokenCopy(id);
    special_diffs += json_tok->IsSpecialToken(id) != gguf_tok->IsSpecialToken(id);
  }
  out["decode_differences"] = decode_diffs;
  out["special_flag_differences"] = special_diffs;
  ok = ok && decode_diffs == 0 && special_diffs == 0;
  expect("special_token_list_equal", json_tok->SpecialTokens() == gguf_tok->SpecialTokens());
  out["special_tokens"] = json_tok->SpecialTokens().size();
  expect("bos_eos_pad_equal", json_tok->GetBosTokenId() == gguf_tok->GetBosTokenId() &&
                                  json_tok->GetEosTokenId() == gguf_tok->GetEosTokenId() &&
                                  json_tok->GetPadTokenId() == gguf_tok->GetPadTokenId());
  // Answer codes: each one token, equal to its trained id, under both.
  std::size_t code_ok = 0;
  for (std::size_t i = 0; i < a.codes.size(); ++i) {
    const auto x = json_tok->Encode(a.codes[i]);
    const auto y = gguf_tok->Encode(a.codes[i]);
    code_ok += x.size() == 1 && x == y && x[0] == a.token_ids[i];
  }
  out["answer_codes_single_trained_token"] = code_ok;
  ok = ok && code_ok == 255;

  // Request rows.
  const std::vector<std::string> watched = {"candidates-v3:57:11778",
                                            "40:iSarcasmEval-A-Ar:iSarcasmEval-A-Ar:test:126",
                                            "40:iSarcasmEval-A-Ar:iSarcasmEval-A-Ar:test:1259"};
  std::size_t rows = 0, identical = 0, identical_errors = 0;
  std::uint64_t total_tokens = 0;
  Value mismatch_ids = Value::array();
  Value watched_counts = Value::object();
  Value per_file = Value::object();
  start = Clock::now();
  for (const auto& file : files) {
    std::ifstream in(file);
    if (!in) throw std::runtime_error("cannot read " + file);
    std::string line;
    std::size_t file_rows = 0;
    while (std::getline(in, line)) {
      if (line.empty()) continue;
      const auto row = gufo::json::parse(line);
      const auto* request = row.find("request");
      if (request == nullptr) throw std::runtime_error("row without request in " + file);
      ++rows;
      ++file_rows;
      std::size_t x_tokens = 0, y_tokens = 0;
      const auto x = EncodeSignature(*request, *json_tok, a.codes, &x_tokens);
      const auto y = EncodeSignature(*request, *gguf_tok, a.codes, &y_tokens);
      const auto id = row.member_str("id");
      if (x == y) {
        ++identical;
        if (x.starts_with("error:")) ++identical_errors;
        else total_tokens += x_tokens;
      } else if (mismatch_ids.size() < 40) {
        mismatch_ids.push_back(id);
      }
      if (std::find(watched.begin(), watched.end(), id) != watched.end()) {
        Value w = Value::object();
        w["tokenizer_json"] = x_tokens;
        w["gguf"] = y_tokens;
        watched_counts[id] = std::move(w);
      }
    }
    per_file[std::filesystem::path(file).filename().string()] = file_rows;
  }
  out["rows"] = rows;
  out["rows_by_file"] = std::move(per_file);
  out["identical"] = identical;
  out["identical_errors"] = identical_errors;
  out["tokens_identical_rows"] = total_tokens;
  out["mismatch_ids"] = std::move(mismatch_ids);
  out["s2_mismatch_rows_native_counts"] = std::move(watched_counts);
  out["tokenizer_json_seconds"] = json_s;
  out["gguf_tokenizer_seconds"] = gguf_s;
  out["encode_seconds"] = Seconds(start);
  out["memory"] = sampler.Report();
  ok = ok && rows > 0 && identical == rows;
  out["ok"] = ok;
  std::cout << out.dump() << '\n';
  return ok ? 0 : 1;
}

}  // namespace

int main(int argc, char** argv) {
  try {
    const std::vector<std::string> args(argv + 1, argv + argc);
    if (args.size() == 2 && args[0] == "selftest") return SelfTest(args[1], {});
    if (args.size() == 3 && args[0] == "selftest") return SelfTest(args[1], args[2]);
    if (!args.empty() && args[0] == "release" && args.size() <= 2)
      return Release(args.size() == 2 ? args[1] : std::string());
    if (args.size() >= 4 && args[0] == "tokens")
      return Tokens(args[1], args[2], std::vector<std::string>(args.begin() + 3, args.end()));
    if (args.size() >= 3 && args[0] == "tensors") {
      std::size_t threads = std::max<std::size_t>(1, std::thread::hardware_concurrency());
      bool repeat = false;
      std::string gguf;
      for (std::size_t i = 3; i < args.size(); ++i) {
        if (args[i] == "--threads" && i + 1 < args.size()) threads = std::stoul(args[++i]);
        else if (args[i] == "--repeat") repeat = true;
        else if (args[i] == "--gguf" && i + 1 < args.size()) gguf = args[++i];
        else throw std::invalid_argument("unknown option " + args[i]);
      }
      return Tensors(args[1], args[2], threads, repeat, gguf);
    }
    std::cerr << "usage: loader_d3_test selftest SCRATCH [PART] | release ROOT | tensors PART MANIFEST [--threads N]"
                 " [--repeat] [--gguf GGUF] | tokens PART GGUF JSONL...\n";
    return 2;
  } catch (const std::exception& e) {
    std::cerr << "loader_d3_test: " << e.what() << '\n';
    return 1;
  }
}
