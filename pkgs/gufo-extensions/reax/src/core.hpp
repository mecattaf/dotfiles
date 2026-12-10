// SPDX-License-Identifier: MIT
#pragma once

#include <gufo/ext/decision.hpp>
#include <gufo/ext/json.hpp>

#include <cstddef>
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
};
class Member {
public:
  virtual ~Member() = default;
  virtual std::string Name() const = 0;
  virtual std::unique_ptr<MemberPlan> Plan(const Value& request) = 0;
  virtual Value Run(const MemberPlan& plan) = 0;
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
}  // namespace reax
