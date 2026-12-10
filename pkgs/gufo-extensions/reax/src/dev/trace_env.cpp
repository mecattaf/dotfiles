// SPDX-License-Identifier: MIT
// Development only: the REAX_TRACE_DIR trace scope, formerly in src/core.cpp.
#include "dev/trace_env.hpp"

#include <unistd.h>

#include <atomic>
#include <bit>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <utility>

namespace reax::dev {
Value WriteTraceArray(const std::filesystem::path& directory,
                      const std::string& file, std::span<const float> values,
                      const std::vector<std::size_t>& shape) {
  static_assert(std::endian::native == std::endian::little,
                "REAX trace files are little-endian float32");
  std::size_t count = 1;
  for (const auto extent : shape) count *= extent;
  if (shape.empty() || count != values.size())
    throw std::logic_error("REAX trace array does not match its shape: " + file);
  std::ofstream output(directory / file, std::ios::binary | std::ios::trunc);
  output.write(reinterpret_cast<const char*>(values.data()),
               static_cast<std::streamsize>(values.size_bytes()));
  output.close();
  if (!output) throw std::runtime_error("cannot write REAX trace file " + (directory / file).string());
  Value entry = Value::object();
  entry["file"] = file;
  entry["dtype"] = "<f4";
  Value dimensions = Value::array();
  for (const auto extent : shape) dimensions.push_back(extent);
  entry["shape"] = std::move(dimensions);
  return entry;
}

void WriteTraceIndex(const std::filesystem::path& directory, const Value& index) {
  std::ofstream output(directory / "index.json", std::ios::binary | std::ios::trunc);
  output << index.dump() << '\n';
  output.close();
  if (!output) throw std::runtime_error("cannot write REAX trace index in " + directory.string());
}

namespace {
class DirectorySink final : public TraceSink {
public:
  explicit DirectorySink(std::filesystem::path directory) : directory_(std::move(directory)) {}
  Value Array(const std::string& file, std::span<const float> values,
              const std::vector<std::size_t>& shape) override {
    return WriteTraceArray(directory_, file, values, shape);
  }
  // The part schema first, then the member's fields in its own order (the
  // files members wrote before the sink existed).
  void Index(const Value& index) override {
    Value out = Value::object();
    out["schema"] = "reax14-native-trace-part-v1";
    for (const auto& [key, value] : index.members()) out[key] = value;
    WriteTraceIndex(directory_, out);
  }

private:
  std::filesystem::path directory_;
};
}  // namespace

std::shared_ptr<TraceSink> DirectoryTraceSink(const std::filesystem::path& directory) {
  return std::make_shared<DirectorySink>(directory);
}

namespace {
// Decisions traced or not by any runner of this process (names directories).
std::atomic<std::size_t> decisions{0};

class TraceScope final : public RequestDiagnostics {
public:
  TraceScope(const char* root, const Value& request, std::span<const Question> questions,
             std::size_t sequence, std::span<const PlannedPart> parts) {
    std::uint64_t hash = 14695981039346656037ULL;  // FNV-1a 64 of the request
    for (const unsigned char byte : request.dump()) {
      hash ^= byte;
      hash *= 1099511628211ULL;
    }
    char hex[17];
    std::snprintf(hex, sizeof hex, "%016llx", static_cast<unsigned long long>(hash));
    char name[96];
    std::snprintf(name, sizeof name, "%06zu-%ld-%s", sequence,
                  static_cast<long>(::getpid()), hex);
    std::filesystem::create_directories(root);
    directory_ = std::filesystem::absolute(std::filesystem::path(root) / name);
    if (!std::filesystem::create_directory(directory_))
      throw std::runtime_error("REAX trace directory already exists: " + directory_.string());
    index_ = Value::object();
    index_["schema"] = "reax14-native-trace-v1";
    index_["qualified"] = false;
    index_["sequence"] = sequence;
    index_["pid"] = static_cast<long long>(::getpid());
    index_["request_fnv1a64"] = std::string(hex);
    Value ids = Value::array();
    for (const auto& question : questions) ids.push_back(question.id);
    index_["questions"] = std::move(ids);
    index_["definitions"] = "src/dev/TRACES.md of the REAX Gufo extension";
    Value traced = Value::object();
    for (const auto& part : parts) {
      Value entry = Value::object();
      entry["tokens"] = part.plan->tokens;
      if (part.plan->tokens <= kTraceTokens) {
        const auto directory = directory_ / part.name;
        std::filesystem::create_directory(directory);
        part.plan->trace = DirectoryTraceSink(directory);
        entry["index"] = part.name + "/index.json";
      } else {
        entry["skipped"] = "more than " + std::to_string(kTraceTokens) + " official tokens";
      }
      traced[part.name] = std::move(entry);
    }
    index_["parts"] = std::move(traced);
  }
  // After every member ran: the index names the response's model/precision.
  void Finish(const std::string& model, const std::string& precision,
              Value& provenance) override {
    index_["model"] = model;
    index_["precision"] = precision;
    WriteTraceIndex(directory_, index_);
    provenance["trace"] = directory_.string();
  }

private:
  std::filesystem::path directory_;
  Value index_;
};
}  // namespace

std::unique_ptr<RequestDiagnostics> TraceRequest(
    const Value& request, std::span<const Question> questions,
    std::span<const PlannedPart> parts) {
  const auto sequence = decisions++;
  const char* root = std::getenv("REAX_TRACE_DIR");
  if (!root || !*root || questions.size() > kTraceQuestions) return nullptr;
  bool eligible = false;
  for (const auto& part : parts) eligible = eligible || part.plan->tokens <= kTraceTokens;
  if (!eligible) return nullptr;
  return std::make_unique<TraceScope>(root, request, questions, sequence, parts);
}

DiagnosticsHook TraceHook() { return &TraceRequest; }
}  // namespace reax::dev
