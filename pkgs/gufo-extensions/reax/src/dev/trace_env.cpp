// SPDX-License-Identifier: MIT
// Development only: the REAX_TRACE_DIR trace scope, formerly in src/core.cpp.
#include "dev/trace_env.hpp"

#include <unistd.h>

#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <stdexcept>
#include <string>

namespace reax::dev {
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
        part.plan->trace = directory_ / part.name;
        std::filesystem::create_directory(part.plan->trace);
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
