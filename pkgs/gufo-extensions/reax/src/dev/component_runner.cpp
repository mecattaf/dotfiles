// SPDX-License-Identifier: MIT
// Development only: the single-member component runner, formerly in
// src/core.cpp.
#include "dev/component_runner.hpp"

#include <mutex>
#include <stdexcept>
#include <vector>

#include "dev/trace_env.hpp"

namespace reax::dev {
namespace {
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
    const std::vector<PlannedPart> traced{{name_, plan.get()}};
    const auto trace = TraceRequest(request, questions, traced);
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
    if (trace) trace->Finish(ModelId(), std::string(PrecisionName(precision_)), provenance);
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

std::unique_ptr<gufo::ext::DecisionRunner> CreateComponentRunner(
    std::unique_ptr<Member> member, Precision precision, bool q8_artifact) {
  return std::make_unique<ComponentRunner>(std::move(member), precision, q8_artifact);
}
std::string ComponentModelId(std::string_view part, bool q8_artifact) {
  return "reax14-component-" + std::string(part) + (q8_artifact ? "-q8" : "-reference");
}
}  // namespace reax::dev
