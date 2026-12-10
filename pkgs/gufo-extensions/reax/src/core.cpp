// SPDX-License-Identifier: MIT
// Probability/coverage rules ported from REAX Engine reax14_core.py at
// 2cccfee650459a3f49fdf33cef1080ac12ac55f6 (MIT); see NOTICE.
#include "core.hpp"

#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <map>
#include <mutex>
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

std::string_view PrecisionName(Precision precision) {
  switch (precision) {
    case Precision::kReference16: return "sequential-16bit-reference";
    case Precision::kD3Q8Candidate: return "sequential-d3-q8_0-candidate";
    case Precision::kUDQ8Candidate: return "sequential-ud-q8_0-candidate";
  }
  throw std::invalid_argument("unknown native REAX precision policy");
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
// Decisions answered by any runner of this process (names trace directories).
std::atomic<std::size_t> decisions{0};

// Explicit per-request trace scope: decides which planned members are traced,
// creates one fresh directory per traced request and writes its top index.
class TraceScope {
public:
  struct Entry { std::string name; MemberPlan* plan; };
  TraceScope(const Value& request, std::span<const Question> questions,
             std::size_t sequence, std::span<const Entry> entries) {
    const char* root = std::getenv("REAX_TRACE_DIR");
    if (!root || !*root || questions.size() > kTraceQuestions) return;
    bool eligible = false;
    for (const auto& entry : entries) eligible = eligible || entry.plan->tokens <= kTraceTokens;
    if (!eligible) return;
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
    index_["definitions"] = "src/TRACES.md of the REAX Gufo extension";
    Value parts = Value::object();
    for (const auto& entry : entries) {
      Value part = Value::object();
      part["tokens"] = entry.plan->tokens;
      if (entry.plan->tokens <= kTraceTokens) {
        entry.plan->trace = directory_ / entry.name;
        std::filesystem::create_directory(entry.plan->trace);
        part["index"] = entry.name + "/index.json";
      } else {
        part["skipped"] = "more than " + std::to_string(kTraceTokens) + " official tokens";
      }
      parts[entry.name] = std::move(part);
    }
    index_["parts"] = std::move(parts);
  }
  // After every member ran: the index names the response's model/precision.
  void Finish(const std::string& model, Precision precision, Value& provenance) {
    if (directory_.empty()) return;
    index_["model"] = model;
    index_["precision"] = std::string(PrecisionName(precision));
    WriteTraceIndex(directory_, index_);
    provenance["trace"] = directory_.string();
  }
private:
  std::filesystem::path directory_;
  Value index_;
};

class Runner final : public gufo::ext::DecisionRunner {
public:
  explicit Runner(std::vector<WeightedMember> members, Precision precision)
      : members_(std::move(members)), precision_(precision) {
    (void)PrecisionName(precision_);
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
  }
  Value Decide(const Value& request) override {
    const std::lock_guard lock(mutex_);
    const auto sequence = decisions++;
    const auto questions = Questions(request);
    struct Planned { WeightedMember* entry; std::unique_ptr<MemberPlan> plan; };
    std::vector<Planned> plans;
    Value provenance = Value::object();
    Value statuses = Value::object();
    for (auto& entry : members_) {
      Value status = Value::object();
      try {
        auto plan = entry.member->Plan(request);
        if (!plan) throw std::runtime_error("native member returned a null plan");
        status["status"] = "supported";
        status["tokens"] = plan->tokens;
        plans.push_back({&entry, std::move(plan)});
      } catch (const std::invalid_argument& error) {
        status["status"] = "unsupported";
        status["reason"] = std::string(error.what()).substr(0, 500);
      }
      statuses[entry.member->Name()] = status;
    }
    if (plans.empty()) throw std::invalid_argument("no member supports request; input is never truncated");
    std::vector<TraceScope::Entry> traced;
    for (const auto& plan : plans) traced.push_back({plan.entry->member->Name(), plan.plan.get()});
    TraceScope trace(request, questions, sequence, traced);
    std::vector<PartResult> results;
    Value used = Value::object();
    Value part_probabilities = Value::object();
    std::vector<double> weights;
    for (const auto& plan : plans) weights.push_back(plan.entry->weight);
    const double total = Sum(weights);
    for (const auto& plan : plans) {
      auto& entry = *plan.entry;
      // Runtime failures deliberately escape this function. Do not retry with
      // fewer members: that would silently change the ensemble's answer.
      results.push_back({entry.member->Name(), entry.weight, entry.member->Run(*plan.plan)});
      part_probabilities[entry.member->Name()] = results.back().distributions;
      statuses[entry.member->Name()]["status"] = "used";
      used[entry.member->Name()] = entry.weight / total;
    }
    provenance["coverage"] = plans.size() == members_.size() ? "all" : "partial";
    provenance["precision"] = std::string(PrecisionName(precision_));
    provenance["qualified"] = false;
    provenance["arithmetic"] =
        precision_ == Precision::kReference16
            ? "U/D BF16 stored weights and FP16 intermediates; Karpo NVFP4-dequantized W4A16; FP32 readouts"
            : precision_ == Precision::kD3Q8Candidate
                ? "U BF16 and Karpo NVFP4-dequantized W4A16 with FP16 intermediates; D3 Q8_0 selected matrices with FP16 inputs, BF16 embedding/GDN alpha/beta/output; FP32 controls/readouts"
                : "U/D selected Q8_0 weights with donor execution arithmetic; BF16 embeddings and D3 GDN alpha/beta/output; Karpo NVFP4-dequantized W4A16; FP32 controls/readouts";
    provenance["parts"] = statuses;
    provenance["weights_used"] = used;
    // Each used member's own calibrated output, as the official run's
    // provenance.part_probabilities: {part: {question: {option: p}}}.
    provenance["part_probabilities"] = std::move(part_probabilities);
    trace.Finish(ModelId(), precision_, provenance);
    Value out = Value::object();
    out["model"] = ModelId();
    out["answers"] = Mix(questions, results);
    out["provenance"] = provenance;
    return out;
  }
  std::string ModelId() const override {
    return precision_ == Precision::kReference16
        ? "reax14-native-reference"
        : precision_ == Precision::kD3Q8Candidate
            ? "reax14-native-d3-q8-candidate" : "reax14-native-ud-q8-candidate";
  }
private:
  std::vector<WeightedMember> members_;
  Precision precision_;
  std::mutex mutex_;
};

std::string ComponentArithmetic(std::string_view part, bool q8) {
  if (part == "karpo") return "Karpo NVFP4-dequantized W4A16 with FP16 intermediates; FP32 readout";
  if (part == "utopia")
    return q8 ? "Utopia selected Q8_0 weights with donor execution arithmetic; BF16 embedding; FP32 controls/readout"
              : "Utopia BF16 stored weights and FP16 intermediates; FP32 readout";
  return q8 ? "D3 Q8_0 selected matrices with FP16 inputs, BF16 embedding/GDN alpha/beta/output; FP32 controls/readout"
            : "D3 BF16 stored weights and FP16 intermediates; FP32 readout";
}

// The former D3-only component runner, generalized to any one member.
class ComponentRunner final : public gufo::ext::DecisionRunner {
public:
  ComponentRunner(std::unique_ptr<Member> member, Precision precision, bool q8)
      : member_(std::move(member)), precision_(precision), q8_(q8) {
    if (!member_) throw std::invalid_argument("null native member");
    (void)PrecisionName(precision_);
    name_ = member_->Name();
    if (name_ != "utopia" && name_ != "karpo" && name_ != "d3u")
      throw std::invalid_argument("REAX component must be utopia, karpo or d3u");
  }
  Value Decide(const Value& request) override {
    const std::lock_guard lock(mutex_);
    const auto sequence = decisions++;
    Value provenance = Value::object();
    provenance["component"] = name_;
    provenance["precision"] = std::string(PrecisionName(precision_));
    provenance["qualified"] = false;
    provenance["arithmetic"] = ComponentArithmetic(name_, q8_);
    Value status = Value::object();
    Value parts = Value::object();
    std::vector<Question> questions;
    std::unique_ptr<MemberPlan> plan;
    try {
      questions = Questions(request);
      plan = member_->Plan(request);
      if (!plan) throw std::runtime_error("native member returned a null plan");
    } catch (const std::invalid_argument& error) {
      // A refusal is this request's answer; the JSONL session continues.
      const auto reason = std::string(error.what()).substr(0, 500);
      status["status"] = "unsupported";
      status["reason"] = reason;
      parts[name_] = std::move(status);
      provenance["coverage"] = "none";
      provenance["parts"] = std::move(parts);
      Value failure = Value::object();
      failure["type"] = "unsupported";
      failure["message"] = reason;
      Value out = Value::object();
      out["model"] = ModelId();
      out["error"] = std::move(failure);
      out["provenance"] = std::move(provenance);
      return out;
    }
    const std::vector<TraceScope::Entry> traced{{name_, plan.get()}};
    TraceScope trace(request, questions, sequence, traced);
    const std::vector<PartResult> results{{name_, 1, member_->Run(*plan)}};
    status["status"] = "used";
    status["tokens"] = plan->tokens;
    parts[name_] = std::move(status);
    Value used = Value::object();
    used[name_] = 1.0;
    Value part_probabilities = Value::object();
    part_probabilities[name_] = results[0].distributions;
    provenance["coverage"] = "component";
    provenance["parts"] = std::move(parts);
    provenance["weights_used"] = std::move(used);
    provenance["part_probabilities"] = std::move(part_probabilities);
    provenance["resident"] = member_->Residency();
    trace.Finish(ModelId(), precision_, provenance);
    Value out = Value::object();
    out["model"] = ModelId();
    out["answers"] = Mix(questions, results);
    out["provenance"] = std::move(provenance);
    return out;
  }
  std::string ModelId() const override { return ComponentModelId(name_, q8_); }
private:
  std::unique_ptr<Member> member_;
  Precision precision_;
  bool q8_;
  std::string name_;
  std::mutex mutex_;
};
}  // namespace

std::unique_ptr<gufo::ext::DecisionRunner> CreateRunner(std::vector<WeightedMember> members, Precision precision) {
  return std::make_unique<Runner>(std::move(members), precision);
}
std::unique_ptr<gufo::ext::DecisionRunner> CreateComponentRunner(
    std::unique_ptr<Member> member, Precision precision, bool q8_artifact) {
  return std::make_unique<ComponentRunner>(std::move(member), precision, q8_artifact);
}
std::string ComponentModelId(std::string_view part, bool q8_artifact) {
  return "reax14-component-" + std::string(part) + (q8_artifact ? "-q8" : "-reference");
}
}  // namespace reax
