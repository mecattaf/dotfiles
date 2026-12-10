// SPDX-License-Identifier: MIT
#pragma once

#include <gufo/ext/decision.hpp>
#include <gufo/ext/json.hpp>

#include <cstddef>
#include <filesystem>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace reax {
using Value = gufo::json::Value;

// An explicit artifact policy; neither candidate is numerically qualified.
enum class Precision { kReference16, kD3Q8Candidate, kUDQ8Candidate };
std::string_view PrecisionName(Precision precision);

struct Question {
  std::string id;
  std::string type;
  std::vector<std::string> keys;
};

// Request validation common to the three released text backends. Member
// planners still validate their own template, tokenizer and capacity.
std::vector<Question> Questions(const Value& request);
// Match json.dumps(ensure_ascii=False) for parsed request values, including
// integer-versus-float spelling. Describe leaves top-level strings verbatim.
std::string PythonJson(const Value& value);
std::string PythonDescribe(const Value& value);
std::vector<double> Distribution(std::span<const double> probabilities,
                                 std::size_t options);
// Gemma: cap=30, T=1. D3: cap=0, T=1.046 for one request question,
// otherwise T=1. Input is the FP32 trained-readout result, not LM logits.
std::vector<double> Calibrate(std::span<const float> logits, float temperature,
                              float cap);
float D3Temperature(std::size_t request_questions);
Value Answer(const Question& question, std::span<const double> probabilities);

struct PartResult {
  std::string name;
  double weight;
  // {question id: {option key: probability}}, after member calibration.
  Value distributions;
};
Value Mix(std::span<const Question> questions,
          std::span<const PartResult> parts);

struct Token {
  std::size_t sequence;
  // Zero is the shared block; a positive segment is a question branch.
  std::size_t segment;
  // Branch positions restart after the shared block (not packed offsets).
  std::size_t position;
};
enum class Attention { kGemmaGlobal, kGemmaSliding, kD3Full, kD3Linear };
bool Visible(const Token& query, const Token& key, Attention attention,
              std::size_t sliding_window = 1024);

// A native member implementation owns immutable tokenization/planning here.
// Plans must be made before any member runs. A planner may reject an input;
// Run failures must propagate instead of silently turning into partial coverage.
struct MemberPlan {
  virtual ~MemberPlan() = default;
  // The official per-part `tokens` (reax14_core plan_part n_tokens): the sum
  // of the planned items' lengths, not the packed forward. Gemma: every
  // planned sequence's whole length; D3: every question's full state+question
  // row. Planners set it; runners report it in provenance.parts.
  std::size_t tokens = 0;
  // Empty unless the runner traces this request (see TRACES.md). The member
  // then writes raw float32 arrays and index.json into this directory.
  std::filesystem::path trace;
};
class Member {
public:
  virtual ~Member() = default;
  virtual std::string Name() const = 0;
  virtual std::unique_ptr<MemberPlan> Plan(const Value& request) = 0;
  virtual Value Run(const MemberPlan& plan) = 0;
  // Component diagnostics for a member that keeps its engine for the process
  // lifetime: {"capacity_tokens", "engine_loads"}; null for per-Run engines.
  virtual Value Residency() const { return {}; }
};
struct WeightedMember {
  std::unique_ptr<Member> member;
  double weight;
};

// Actual Gufo public capability integration. It requires three concrete native
// members; this package registers no provider until those scorers exist.
std::unique_ptr<gufo::ext::DecisionRunner> CreateRunner(
    std::vector<WeightedMember> members,
    Precision precision = Precision::kReference16);

// Diagnostic single-member runner (profile schema reax14-native-component-v1).
// The member should be resident so `gufo decide --jsonl` uploads its weights
// once. Responses mark provenance.component and are never qualified. Gufo
// 0.41.0 `decide --jsonl` ends the session on any provider exception, so a
// request this member's planner refuses (std::invalid_argument before Run) is
// answered with an "error" object instead; Run failures still propagate.
std::unique_ptr<gufo::ext::DecisionRunner> CreateComponentRunner(
    std::unique_ptr<Member> member, Precision precision, bool q8_artifact);
// reax14-component-<part>-reference or reax14-component-<part>-q8.
std::string ComponentModelId(std::string_view part, bool q8_artifact);

// Layer traces are explicit diagnostics: off unless REAX_TRACE_DIR is set,
// and only for requests of at most kTraceQuestions questions whose member
// plan has at most kTraceTokens official tokens.
inline constexpr std::size_t kTraceQuestions = 4;
inline constexpr std::size_t kTraceTokens = 4096;
// Writes values as raw little-endian float32 (C order) to directory/file and
// returns its index entry {"file", "dtype", "shape"}.
Value WriteTraceArray(const std::filesystem::path& directory,
                      const std::string& file, std::span<const float> values,
                      const std::vector<std::size_t>& shape);
void WriteTraceIndex(const std::filesystem::path& directory, const Value& index);
}  // namespace reax
