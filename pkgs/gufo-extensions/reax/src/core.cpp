// SPDX-License-Identifier: MIT
// Probability/coverage rules ported from REAX Engine reax14_core.py at
// 2cccfee650459a3f49fdf33cef1080ac12ac55f6 (MIT); see NOTICE.
#include "core.hpp"

#include <algorithm>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <mutex>
#include <numeric>
#include <set>
#include <stdexcept>
#include <utility>

namespace reax {
namespace {
const Value& Field(const Value& value, const char* field) {
  const Value* found = value.find(field);
  if (!found) throw std::invalid_argument(std::string("missing field: ") + field);
  return *found;
}
bool Truthy(const Value& value) {
  if (value.is_null()) return false;
  if (value.is_bool()) return value.as_bool();
  if (value.is_string()) return !value.str().empty();
  if (value.is_number()) return value.as_double() != 0;
  return value.size() != 0;
}
bool ImagePart(const Value& value) {
  if (value.is_object()) {
    const Value* image = value.find("image_url");
    if (value.member_str("type") == "image_url" && image && image->is_object())
      return true;
    for (const auto& [key, child] : value.members())
      if (ImagePart(child)) return true;
  }
  if (value.is_array())
    for (const auto& child : value.items())
      if (ImagePart(child)) return true;
  return false;
}
double Sum(std::span<const double> values) {
  long double sum = 0;
  for (const double value : values) sum += value;
  return static_cast<double>(sum);
}
void Weight(double value) {
  if (!std::isfinite(value) || value <= 0)
    throw std::invalid_argument("member weight must be finite and positive");
}
}  // namespace

std::vector<Question> Questions(const Value& request) {
  if (!request.is_object()) throw std::invalid_argument("request must be an object");
  const Value& state = Field(request, "state");
  const Value& questions = Field(request, "questions");
  if (!questions.is_object() || questions.size() == 0)
    throw std::invalid_argument("request needs at least one question");
  for (const auto* key : {"images", "assets"}) {
    const Value* value = request.find(key);
    if (value && Truthy(*value)) throw std::invalid_argument("REAX release is text only");
  }
  const Value* screenshot = state.find("viewport_screenshot");
  if ((screenshot && Truthy(*screenshot)) || ImagePart(state))
    throw std::invalid_argument("REAX release is text only");
  std::vector<Question> out;
  for (const auto& [id, value] : questions.members()) {
    if (id.empty() || !value.is_object())
      throw std::invalid_argument("question needs a nonempty id and object value");
    Question question{id, value.member_str("type"), {}};
    for (const auto* key : {"instructions", "criteria"}) {
      const Value* part = value.find(key);
      if (part && ImagePart(*part)) throw std::invalid_argument("REAX release is text only");
    }
    const Value* criteria = value.find("criteria");
    if (question.type == "choice") {
      if (!criteria || !criteria->is_object())
        throw std::invalid_argument("choice criteria must be an object");
      for (const auto& [key, description] : criteria->members()) question.keys.push_back(key);
    } else if (question.type == "score") {
      if (!criteria || !criteria->is_array() || criteria->size() < 2)
        throw std::invalid_argument("score criteria must have at least two levels");
      for (std::size_t i = 0; i < criteria->size(); ++i) question.keys.push_back(std::to_string(i));
    } else if (question.type == "noul") {
      if (criteria && Truthy(*criteria) && !criteria->is_object())
        throw std::invalid_argument("noul criteria must be an object");
      question.keys = {"false", "true"};
    } else {
      throw std::invalid_argument("unsupported question type: " + question.type);
    }
    if (question.keys.empty() || question.keys.size() > 255)
      throw std::invalid_argument("a question needs 1..255 options");
    out.push_back(std::move(question));
  }
  return out;
}

std::vector<double> Distribution(std::span<const double> probabilities,
                                 std::size_t options) {
  if (probabilities.size() != options || options == 0)
    throw std::runtime_error("member probability count differs from option count");
  for (double p : probabilities)
    if (!std::isfinite(p) || p < 0 || p > 1 + 1e-6)
      throw std::runtime_error("invalid member probability");
  const double total = Sum(probabilities);
  if (total <= 0 || std::abs(total - 1) > 0.01)
    throw std::runtime_error("member probabilities do not sum to one");
  std::vector<double> out;
  for (double p : probabilities) out.push_back(p / total);
  return out;
}

std::vector<double> Calibrate(std::span<const float> logits, float temperature,
                              float cap) {
  if (logits.empty() || !std::isfinite(temperature) || temperature <= 0 ||
      !std::isfinite(cap) || cap < 0)
    throw std::invalid_argument("invalid calibrated readout geometry");
  std::vector<float> scaled;
  for (float value : logits) {
    if (!std::isfinite(value)) throw std::runtime_error("nonfinite trained readout");
    if (cap > 0) value = cap * std::tanh(value / cap);
    scaled.push_back(value / temperature);
  }
  const float largest = *std::max_element(scaled.begin(), scaled.end());
  std::vector<double> out;
  for (float value : scaled) out.push_back(std::exp(static_cast<double>(value - largest)));
  const double total = Sum(out);
  for (double& value : out) value /= total;
  return out;
}
float D3Temperature(std::size_t request_questions) {
  if (request_questions == 0) throw std::invalid_argument("empty request");
  return request_questions == 1 ? 1.046F : 1.0F;
}

Value Answer(const Question& question, std::span<const double> probabilities) {
  const auto p = Distribution(probabilities, question.keys.size());
  Value out = Value::object();
  out["type"] = question.type;
  if (question.type == "noul") {
    if (question.keys != std::vector<std::string>{"false", "true"})
      throw std::invalid_argument("noul key order must be false, true");
    out["noul"] = p[1];
    return out;
  }
  Value distribution = Value::object();
  for (std::size_t i = 0; i < p.size(); ++i) distribution[question.keys[i]] = p[i];
  out["probabilities"] = distribution;
  if (question.type == "choice") {
    std::size_t best = 0;
    for (std::size_t i = 1; i < p.size(); ++i)
      if (p[i] > p[best] || (p[i] == p[best] && question.keys[i] < question.keys[best])) best = i;
    out["choice"] = question.keys[best];
  } else if (question.type == "score") {
    long double score = 0;
    for (std::size_t i = 0; i < p.size(); ++i) score += i * static_cast<long double>(p[i]);
    out["score"] = static_cast<double>(score);
  } else {
    throw std::invalid_argument("unsupported answer type");
  }
  return out;
}

Value Mix(std::span<const Question> questions, std::span<const PartResult> parts) {
  if (parts.empty()) throw std::invalid_argument("no supported members; input is never truncated");
  std::set<std::string> names;
  std::vector<double> weights;
  for (const auto& part : parts) {
    Weight(part.weight);
    if (!names.insert(part.name).second) throw std::invalid_argument("duplicate member name");
    if (!part.distributions.is_object() || part.distributions.size() != questions.size())
      throw std::runtime_error("member returned wrong question set");
    weights.push_back(part.weight);
  }
  const double total_weight = Sum(weights);
  if (!std::isfinite(total_weight)) throw std::invalid_argument("member weights overflow");
  Value out = Value::object();
  for (const auto& question : questions) {
    std::vector<long double> sums(question.keys.size(), 0);
    for (const auto& part : parts) {
      const Value* row = part.distributions.find(question.id);
      if (!row || !row->is_object() || row->size() != question.keys.size())
        throw std::runtime_error("member returned wrong option set");
      std::vector<double> values;
      for (const auto& key : question.keys) {
        const Value* value = row->find(key);
        if (!value || !value->is_number()) throw std::runtime_error("member omitted an option probability");
        values.push_back(value->as_double());
      }
      const auto probabilities = Distribution(values, question.keys.size());
      for (std::size_t i = 0; i < sums.size(); ++i)
        sums[i] += static_cast<long double>(part.weight) * probabilities[i];
    }
    std::vector<double> probabilities;
    for (const long double sum : sums) probabilities.push_back(static_cast<double>(sum / total_weight));
    out[question.id] = Answer(question, probabilities);
  }
  return out;
}

bool Visible(const Token& query, const Token& key, Attention attention,
              std::size_t sliding_window) {
  if (query.sequence != key.sequence ||
      (key.segment != 0 && key.segment != query.segment)) return false;
  if (attention == Attention::kGemmaSliding) {
    if (sliding_window == 0) throw std::invalid_argument("empty sliding window");
    return key.position <= query.position && query.position - key.position < sliding_window;
  }
  if (attention == Attention::kD3Linear) return key.position <= query.position;
  return true;
}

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
using Clock = std::chrono::steady_clock;
double Milliseconds(Clock::time_point since) {
  return std::chrono::duration<double, std::milli>(Clock::now() - since).count();
}
std::string GiB(std::uint64_t bytes) {
  char text[48];
  std::snprintf(text, sizeof text, "%.2f GiB", static_cast<double>(bytes) / 1073741824.0);
  return text;
}

// One request's use of the arena: mapped on entry, returned on every exit.
class ArenaRequest {
public:
  ArenaRequest(PassArena& arena, std::uint64_t bytes) : arena_(arena) {
    try {
      arena_.Begin(bytes);
    } catch (...) {
      arena_.End();
      throw;
    }
  }
  ~ArenaRequest() { arena_.End(); }
  ArenaRequest(const ArenaRequest&) = delete;
  ArenaRequest& operator=(const ArenaRequest&) = delete;
private:
  PassArena& arena_;
};

class Runner final : public gufo::ext::DecisionRunner {
public:
  Runner(std::vector<WeightedMember> members, Ensemble ensemble,
         RunnerResources resources)
      : members_(std::move(members)), ensemble_(std::move(ensemble)),
        arena_(std::move(resources.arena)), memory_(std::move(resources.memory)),
        diagnostics_(std::move(resources.diagnostics)) {
    if (!arena_ || !memory_)
      throw std::invalid_argument("REAX runner needs a pass arena and a live-memory query");
    if (ensemble_.model_id.empty() || ensemble_.precision.empty())
      throw std::invalid_argument("REAX runner needs a model id and a precision");
    std::set<std::string> names;
    for (const auto& entry : members_) {
      if (!entry.member) throw std::invalid_argument("null native member");
      Weight(entry.weight);
      if (!names.insert(entry.member->Name()).second) throw std::invalid_argument("duplicate native member");
    }
    if (names != std::set<std::string>{"utopia", "karpo", "d3u"})
      throw std::invalid_argument("REAX-1.4 requires utopia, karpo and d3u native members");
    for (const auto& entry : members_)
      if (entry.weight != members_[0].weight)
        throw std::invalid_argument("REAX-1.4 release uses equal member weights");
    for (auto& entry : members_) entry.member->SetPassAllocator(arena_.get());
    LoadMembers();
  }
  Value Decide(const Value& request) override {
    const std::lock_guard lock(mutex_);
    const auto questions = Questions(request);
    struct Planned {
      WeightedMember* entry;
      std::string name;
      std::unique_ptr<MemberPlan> plan;
      std::uint64_t pass_bytes = 0;
    };
    std::vector<Planned> plans;
    Value statuses = Value::object();
    for (auto& entry : members_) {
      const auto name = entry.member->Name();
      Value status = Value::object();
      const auto start = Clock::now();
      try {
        auto plan = entry.member->Plan(request);
        if (!plan) throw std::runtime_error("native member returned a null plan");
        status["status"] = "supported";
        status["tokens"] = plan->tokens;
        plans.push_back({&entry, name, std::move(plan)});
      } catch (const std::invalid_argument& error) {
        status["status"] = "unsupported";
        status["reason"] = std::string(error.what()).substr(0, 500);
      }
      status["plan_ms"] = Milliseconds(start);
      statuses[name] = std::move(status);
    }
    if (plans.empty()) throw std::invalid_argument("no member supports request; input is never truncated");

    // Admission, before any member runs. A refusal fails the whole request;
    // it is never a planner refusal, which would silently drop a member.
    std::uint64_t pass_bytes = 0;
    for (auto& planned : plans) {
      try {
        planned.pass_bytes = planned.entry->member->PassBytes(*planned.plan);
      } catch (const std::exception& error) {
        throw std::runtime_error("REAX member " + planned.name +
                                 " cannot size its pass: " + error.what());
      }
      pass_bytes = std::max(pass_bytes, planned.pass_bytes);
    }
    const auto arena_bytes = PassArena::TakeBytes(pass_bytes);
    const auto need = arena_bytes + kAdmissionMarginBytes;
    auto live = memory_();
    if (live.free_bytes < need)
      throw std::runtime_error("REAX admission refused: this request needs " + GiB(need) +
                               " (largest member pass " + GiB(arena_bytes) + " plus a " +
                               GiB(kAdmissionMarginBytes) + " margin) and " +
                               GiB(live.free_bytes) + " is free " + live.detail.dump() +
                               "; no member ran");
    Value admission = Value::object();
    admission["pass_bytes"] = pass_bytes;
    admission["arena_bytes"] = arena_bytes;
    admission["margin_bytes"] = kAdmissionMarginBytes;
    admission["need_bytes"] = need;
    admission["free_bytes"] = live.free_bytes;
    admission["readings"] = std::move(live.detail);

    std::unique_ptr<RequestDiagnostics> diagnostics;
    if (diagnostics_) {
      std::vector<PlannedPart> parts;
      for (const auto& planned : plans) parts.push_back({planned.name, planned.plan.get()});
      diagnostics = diagnostics_(request, questions, parts);
    }
    std::vector<double> weights;
    for (const auto& planned : plans) weights.push_back(planned.entry->weight);
    const double total = Sum(weights);
    std::vector<PartResult> results;
    Value used = Value::object();
    Value part_probabilities = Value::object();
    {
      const ArenaRequest scope(*arena_, arena_bytes);
      for (const auto& planned : plans) {
        const auto start = Clock::now();
        // Runtime failures deliberately escape this function. Do not retry with
        // fewer members: that would silently change the ensemble's answer.
        auto distributions = planned.entry->member->Run(*planned.plan);
        // Waits for this member's device work: the next member reuses the memory.
        arena_->Reset();
        auto& status = statuses[planned.name];
        status["status"] = "used";
        status["run_ms"] = Milliseconds(start);
        status["pass_bytes"] = planned.pass_bytes;
        // Each used member's own calibrated output, as the official run's
        // provenance.part_probabilities: {part: {question: {option: p}}}.
        part_probabilities[planned.name] = distributions;
        used[planned.name] = planned.entry->weight / total;
        results.push_back({planned.name, planned.entry->weight, std::move(distributions)});
      }
    }
    Value provenance = Value::object();
    provenance["coverage"] = plans.size() == members_.size() ? "all" : "partial";
    provenance["precision"] = ensemble_.precision;
    provenance["qualified"] = ensemble_.qualified;
    provenance["arithmetic"] = ensemble_.arithmetic;
    if (!ensemble_.settings.is_null()) provenance["settings"] = ensemble_.settings;
    provenance["parts"] = std::move(statuses);
    provenance["weights_used"] = std::move(used);
    provenance["part_probabilities"] = std::move(part_probabilities);
    provenance["resident"] = resident_;
    Value memory = Value::object();
    memory["admission"] = std::move(admission);
    memory["arena"] = arena_->Describe();
    provenance["memory"] = std::move(memory);
    if (diagnostics) diagnostics->Finish(ensemble_.model_id, ensemble_.precision, provenance);
    Value out = Value::object();
    out["model"] = ensemble_.model_id;
    out["answers"] = Mix(questions, results);
    out["provenance"] = std::move(provenance);
    return out;
  }
  std::string ModelId() const override { return ensemble_.model_id; }

private:
  // Largest first, so the biggest upload meets the least fragmented memory;
  // ties keep the member order.
  void LoadMembers() {
    std::vector<std::uint64_t> bytes;
    for (const auto& entry : members_) bytes.push_back(entry.member->ResidentBytes());
    std::vector<std::size_t> order(members_.size());
    std::iota(order.begin(), order.end(), std::size_t{0});
    std::stable_sort(order.begin(), order.end(),
                     [&](std::size_t a, std::size_t b) { return bytes[a] > bytes[b]; });
    Value resident = Value::object();
    for (std::size_t rank = 0; rank < order.size(); ++rank) {
      auto& member = *members_[order[rank]].member;
      const auto name = member.Name();
      const auto weights = bytes[order[rank]];
      if (weights != 0) {
        const auto live = memory_();
        if (live.free_bytes < weights + kAdmissionMarginBytes)
          throw std::runtime_error("REAX cannot load " + name + ": its weights need " +
                                   GiB(weights) + " plus a " + GiB(kAdmissionMarginBytes) +
                                   " margin and " + GiB(live.free_bytes) + " is free");
      }
      const auto start = Clock::now();
      member.Load();
      Value entry = Value::object();
      entry["order"] = rank;
      entry["load_ms"] = Milliseconds(start);
      entry["resident_bytes"] = member.ResidentBytes();
      resident[name] = std::move(entry);
    }
    resident_ = std::move(resident);
  }

  std::vector<WeightedMember> members_;
  Ensemble ensemble_;
  std::unique_ptr<PassArena> arena_;
  std::function<LiveMemory()> memory_;
  DiagnosticsHook diagnostics_;
  Value resident_;
  std::mutex mutex_;
};
}  // namespace

std::unique_ptr<gufo::ext::DecisionRunner> CreateRunner(
    std::vector<WeightedMember> members, Ensemble ensemble, RunnerResources resources) {
  return std::make_unique<Runner>(std::move(members), std::move(ensemble), std::move(resources));
}
}  // namespace reax
