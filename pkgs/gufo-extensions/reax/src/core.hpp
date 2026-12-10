// SPDX-License-Identifier: MIT
#pragma once

#include <gufo/ext/decision.hpp>
#include <gufo/ext/json.hpp>

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <vector>

#include "pass_allocator.hpp"
#include "pass_arena.hpp"

namespace reax {
using Value = gufo::json::Value;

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

// Where a traced member stores its raw float32 arrays and its index. Only the
// development diagnostics (src/dev, REAX_DEV=ON) create one; the release
// never traces and this file writes nothing.
class TraceSink {
public:
  virtual ~TraceSink() = default;
  // Stores `values` (C order, `shape`) as `file`; returns its index entry.
  virtual Value Array(const std::string& file, std::span<const float> values,
                      const std::vector<std::size_t>& shape) = 0;
  // Stores the member's index once all its arrays are stored.
  virtual void Index(const Value& index) = 0;
};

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
  // Null unless a development diagnostic traces this request; the member
  // then hands its arrays and index to this sink.
  std::shared_ptr<TraceSink> trace;
};
class Member {
public:
  virtual ~Member() = default;
  virtual std::string Name() const = 0;
  // Refuses an input with std::invalid_argument (the member is then
  // "unsupported" for this request: partial coverage). Every input whose pass
  // PassBytes cannot size must be refused here.
  virtual std::unique_ptr<MemberPlan> Plan(const Value& request) = 0;
  virtual Value Run(const MemberPlan& plan) = 0;

  // Residency (CreateRunner). A member that keeps its weights on the device
  // for the runner's lifetime overrides all four; the defaults describe a
  // member that loads inside Run and takes no shared pass memory.
  //
  // Device bytes the member holds once loaded, known from metadata before
  // Load(), so the runner can load the largest member first.
  virtual std::uint64_t ResidentBytes() const { return 0; }
  // Uploads the weights. Idempotent: once loaded, a call does nothing.
  // Throws on failure.
  virtual void Load() {}
  // Device bytes Run(plan) takes from the PassAllocator: every Take rounded up
  // to PassArena::kAlignment (PassArena::TakeBytes). 0 when it takes none.
  virtual std::uint64_t PassBytes(const MemberPlan& plan) const {
    (void)plan;
    return 0;
  }
  // Where Run takes its pass memory. The runner sets it once, before Load().
  // It resets the allocator after every member's Run, so Run takes its
  // memory again on every call (see PassArena).
  virtual void SetPassAllocator(PassAllocator* allocator) { (void)allocator; }

  // Development diagnostics for a member that keeps its engine for the
  // process lifetime; null otherwise.
  virtual Value Residency() const { return {}; }
};
struct WeightedMember {
  std::unique_ptr<Member> member;
  double weight;
};

// What a runner says about itself in every response. The provider picks it
// for its route; the release identity comes from src/release_defaults.hpp.
struct Ensemble {
  std::string model_id;
  // provenance.precision and provenance.arithmetic.
  std::string precision;
  std::string arithmetic;
  // provenance.qualified: true only once the configuration passed its
  // published-output acceptance.
  bool qualified = false;
  // provenance.settings, for example the release defaults; omitted if null.
  Value settings;
};

// One planned member of one request.
struct PlannedPart {
  std::string name;
  MemberPlan* plan;
};
// Per-request development diagnostics (src/dev). The release has none.
class RequestDiagnostics {
public:
  virtual ~RequestDiagnostics() = default;
  // After every member ran, before the response is returned.
  virtual void Finish(const std::string& model, const std::string& precision,
                      Value& provenance) = 0;
};
// Called for each admitted request after planning and before any member
// runs; it may mark plans (MemberPlan::trace). It may return null.
using DiagnosticsHook = std::function<std::unique_ptr<RequestDiagnostics>(
    const Value& request, std::span<const Question> questions,
    std::span<const PlannedPart> parts)>;

// Admission keeps this much free beyond the largest pass of a request, and
// beyond a member's weights at load.
inline constexpr std::uint64_t kAdmissionMarginBytes = std::uint64_t{2} << 30;

struct RunnerResources {
  // The shared pass memory; the runner owns it and hands it to every member.
  std::unique_ptr<PassArena> arena;
  // Live memory for admission (QueryLiveMemory on the device).
  std::function<LiveMemory()> memory;
  // Development diagnostics only; empty in the release.
  DiagnosticsHook diagnostics;
};

// The REAX-1.4 ensemble runner (Gufo's DecisionRunner). It requires the three
// native members utopia, karpo and d3u with equal weights.
//
// Creation hands every member the arena, then loads all members, largest
// ResidentBytes first, each after an admission check of its weights against
// live memory. Any refusal or load failure fails creation.
//
// Decide plans every member (a planner's std::invalid_argument makes that
// member unsupported: partial coverage), then admits the request: the largest
// PassBytes among the planned members, rounded to the arena alignment, plus
// kAdmissionMarginBytes must not exceed live memory. A refusal throws
// std::runtime_error before any member runs: the whole request fails and never
// returns a partial answer; the runner serves the next request. Members then
// run one after another in the arena, which is reset (device synchronized)
// after each. Provenance adds per-member plan/run milliseconds and pass
// bytes, load milliseconds and resident bytes, and the admission readings.
std::unique_ptr<gufo::ext::DecisionRunner> CreateRunner(
    std::vector<WeightedMember> members, Ensemble ensemble,
    RunnerResources resources);
}  // namespace reax
