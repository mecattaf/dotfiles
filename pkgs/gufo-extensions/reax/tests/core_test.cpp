// SPDX-License-Identifier: MIT
#include "core.hpp"

#include <unistd.h>

#include <algorithm>

#include <array>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <iterator>
#include <limits>
#include <stdexcept>
#include <vector>

namespace {
void Check(bool condition) {
  if (!condition) throw std::runtime_error("core assertion failed");
}
void Near(double actual, double expected, double tolerance = 1e-12) {
  if (std::abs(actual - expected) > tolerance) throw std::runtime_error("numerical mismatch");
}
void Throws(const std::function<void()>& test) {
  try { test(); } catch (const std::exception&) { return; }
  throw std::runtime_error("expected refusal");
}
reax::Value Json(const char* text) { return gufo::json::parse(text); }
struct Plan final : reax::MemberPlan {};
class Member final : public reax::Member {
public:
  Member(std::string name, reax::Value result, std::vector<std::string>* calls,
           bool unsupported = false, bool fail = false, std::size_t tokens = 0)
      : name_(std::move(name)), result_(std::move(result)), calls_(calls),
        unsupported_(unsupported), fail_(fail), tokens_(tokens) {}
  std::string Name() const override { return name_; }
  std::unique_ptr<reax::MemberPlan> Plan(const reax::Value& request) override {
    calls_->push_back("plan:" + name_);
    if (unsupported_ || request.find("refuse")) throw std::invalid_argument("too long");
    auto plan = std::make_unique<::Plan>();
    plan->tokens = tokens_;
    return plan;
  }
  reax::Value Run(const reax::MemberPlan& plan) override {
    calls_->push_back("run:" + name_);
    if (fail_) throw std::runtime_error("native member execution failed");
    if (!plan.trace.empty()) {
      calls_->push_back("trace:" + name_);
      if (!std::filesystem::is_directory(plan.trace)) throw std::runtime_error("trace directory missing");
      const std::array<float, 6> values{1, 2, 3, 4, 5, 6};
      auto index = reax::Value::object();
      index["array"] = reax::WriteTraceArray(plan.trace, "a.f32", values, {2, 3});
      reax::WriteTraceIndex(plan.trace, index);
    }
    return result_;
  }
private:
  std::string name_;
  reax::Value result_;
  std::vector<std::string>* calls_;
  bool unsupported_;
  bool fail_;
  std::size_t tokens_;
};
reax::Value ReadJson(const std::filesystem::path& path) {
  std::ifstream input(path);
  return gufo::json::parse(std::string(std::istreambuf_iterator<char>(input), {}));
}
}  // namespace

int main() {
  using reax::Attention;
  const auto request = Json(R"({"state":"text","questions":{"q":{"type":"choice","criteria":{"z":"last","a":"first"}}}})");
  const auto questions = reax::Questions(request);
  const auto u = Json(R"({"q":{"a":0.6,"z":0.4}})");
  const auto k = Json(R"({"q":{"z":0.8,"a":0.2}})");
  const auto d = Json(R"({"q":{"a":0.4,"z":0.6}})");
  const std::vector<reax::PartResult> parts{{"utopia",1,u},{"karpo",1,k},{"d3u",1,d}};
  auto answer = reax::Mix(questions, parts);
  Near(answer.find("q")->find("probabilities")->find("z")->as_double(), 0.6);
  Check(answer.find("q")->member_str("choice") == "z");
  const std::vector<double> tie{0.5, 0.5};
  Check(reax::Answer(questions[0], tie).member_str("choice") == "a");
  const reax::Question score{"s", "score", {"0", "1", "2"}};
  const std::vector<double> score_p{0.2,0.3,0.5};
  Near(reax::Answer(score, score_p).member_double("score"), 1.3);
  const reax::Question noul{"n", "noul", {"false", "true"}};
  const std::vector<double> noul_p{0.9,0.1};
  Near(reax::Answer(noul,noul_p).member_double("noul"),0.1);
  const std::vector<double> bad{0.4,0.4}, nan{std::numeric_limits<double>::quiet_NaN(),0.5};
  Throws([&]{ reax::Distribution(bad,2); });
  Throws([&]{ reax::Distribution(nan,2); });
  Throws([&]{ reax::Questions(Json(R"({"state":"x","questions":{"q":{"type":"score","criteria":["one"]}}})")); });
  Throws([&]{ reax::Questions(Json(R"({"state":{"viewport_screenshot":"x"},"questions":{"q":{"type":"noul"}}})")); });
  Throws([&]{ reax::Questions(Json(R"({"state":"x","questions":{"q":{"type":"noul","instructions":[{"type":"image_url","image_url":{"url":"x"}}]}}})")); });
  const std::vector<float> logits{0,1};
  const auto calibrated = reax::Calibrate(logits,1,0);
  Near(calibrated[1],1/(1+std::exp(-1.0)));
  Near(reax::D3Temperature(1),1.046,1e-6);
  Near(reax::D3Temperature(2),1);
  Check(reax::Visible({0,1,2048},{0,0,2048},Attention::kGemmaGlobal));
  Check(!reax::Visible({0,0,2048},{0,1,2048},Attention::kGemmaGlobal));
  Check(!reax::Visible({0,1,2048},{0,2,2048},Attention::kGemmaGlobal));
  Check(!reax::Visible({0,1,2048},{1,1,2048},Attention::kGemmaGlobal));
  Check(reax::Visible({0,1,2048},{0,0,1025},Attention::kGemmaSliding));
  Check(!reax::Visible({0,1,2048},{0,0,1024},Attention::kGemmaSliding));
  Check(!reax::Visible({0,1,2048},{0,1,2049},Attention::kGemmaSliding));
  Check(reax::Visible({0,1,2048},{0,1,2049},Attention::kD3Full));
  Check(!reax::Visible({0,1,2048},{0,1,2049},Attention::kD3Linear));
  std::vector<std::string> calls;
  auto entries = [&] (bool partial, bool fail) {
    std::vector<reax::WeightedMember> members;
    members.push_back({std::make_unique<Member>("utopia",u,&calls,partial),1});
    members.push_back({std::make_unique<Member>("karpo",k,&calls,partial),1});
    members.push_back({std::make_unique<Member>("d3u",d,&calls,false,fail),1});
    return members;
  };
  auto runner = reax::CreateRunner(entries(false,false));
  auto result = runner->Decide(request);
  Check(calls == std::vector<std::string>{"plan:utopia","plan:karpo","plan:d3u","run:utopia","run:karpo","run:d3u"});
  Check(result.find("provenance")->member_str("coverage") == "all");
  Check(result.find("provenance")->member_str("precision") == "sequential-16bit-reference");
  Check(runner->ModelId() == "reax14-native-reference");
  runner = reax::CreateRunner(entries(false,false), reax::Precision::kD3Q8Candidate);
  result = runner->Decide(request);
  Check(runner->ModelId() == "reax14-native-d3-q8-candidate");
  Check(result.find("provenance")->member_str("precision") == "sequential-d3-q8_0-candidate");
  Check(result.find("provenance")->find("qualified")->is_bool());
  Check(!result.find("provenance")->find("qualified")->as_bool());
  runner = reax::CreateRunner(entries(false,false), reax::Precision::kUDQ8Candidate);
  result = runner->Decide(request);
  Check(runner->ModelId() == "reax14-native-ud-q8-candidate");
  Check(result.find("provenance")->member_str("precision") == "sequential-ud-q8_0-candidate");
  calls.clear();
  runner = reax::CreateRunner(entries(true,false));
  result = runner->Decide(request);
  Check(result.find("provenance")->member_str("coverage") == "partial");
  Near(result.find("answers")->find("q")->find("probabilities")->member_double("z"),0.6);
  calls.clear();
  runner = reax::CreateRunner(entries(false,true));
  Throws([&]{runner->Decide(request);});
  Check(calls.back()=="run:d3u");

  // Superset provenance: per-part probabilities and official token counts.
  ::unsetenv("REAX_TRACE_DIR");
  auto counted = [&] (std::size_t d3_tokens) {
    std::vector<reax::WeightedMember> members;
    members.push_back({std::make_unique<Member>("utopia",u,&calls,false,false,100),1});
    members.push_back({std::make_unique<Member>("karpo",k,&calls,false,false,101),1});
    members.push_back({std::make_unique<Member>("d3u",d,&calls,false,false,d3_tokens),1});
    return members;
  };
  calls.clear();
  runner = reax::CreateRunner(counted(5000));
  result = runner->Decide(request);
  const auto* provenance = result.find("provenance");
  Check(provenance->find("parts")->find("utopia")->member_size("tokens") == 100);
  Check(provenance->find("parts")->find("d3u")->member_size("tokens") == 5000);
  Check(provenance->find("parts")->find("karpo")->member_str("status") == "used");
  Near(provenance->find("part_probabilities")->find("karpo")->find("q")->member_double("z"),0.8);
  Near(provenance->find("part_probabilities")->find("d3u")->find("q")->member_double("a"),0.4);
  Near(result.find("answers")->find("q")->find("probabilities")->member_double("z"),0.6);
  Check(!provenance->find("trace"));
  for (const auto& call : calls) Check(call.rfind("trace:", 0) != 0);

  // Traces: only with REAX_TRACE_DIR, only members within the token bound.
  const std::filesystem::path traces =
      std::filesystem::temp_directory_path() / ("reax-core-trace-" + std::to_string(::getpid()));
  std::filesystem::remove_all(traces);
  ::setenv("REAX_TRACE_DIR", traces.c_str(), 1);
  calls.clear();
  runner = reax::CreateRunner(counted(5000));
  result = runner->Decide(request);
  const auto traced = std::filesystem::path(result.find("provenance")->member_str("trace"));
  Check(traced.parent_path() == std::filesystem::absolute(traces));
  const auto index = ReadJson(traced / "index.json");
  Check(index.member_str("schema") == "reax14-native-trace-v1");
  Check(index.member_str("model") == "reax14-native-reference");
  Check(index.find("parts")->find("utopia")->member_str("index") == "utopia/index.json");
  Check(index.find("parts")->find("d3u")->find("skipped") != nullptr);
  Check(std::filesystem::file_size(traced / "karpo" / "a.f32") == 24);
  Check(ReadJson(traced / "karpo" / "index.json").find("array")->find("shape")->size() == 2);
  Check(!std::filesystem::exists(traced / "d3u"));
  Check(std::count(calls.begin(), calls.end(), std::string("trace:d3u")) == 0);
  Check(std::count(calls.begin(), calls.end(), std::string("trace:utopia")) == 1);
  const auto many = Json(R"({"state":"text","questions":{"a":{"type":"noul"},"b":{"type":"noul"},"c":{"type":"noul"},"d":{"type":"noul"},"e":{"type":"noul"}}})");
  const auto bins = Json(R"({"a":{"false":0.5,"true":0.5},"b":{"false":0.5,"true":0.5},"c":{"false":0.5,"true":0.5},"d":{"false":0.5,"true":0.5},"e":{"false":0.5,"true":0.5}})");
  std::vector<reax::WeightedMember> five;
  five.push_back({std::make_unique<Member>("utopia",bins,&calls,false,false,10),1});
  five.push_back({std::make_unique<Member>("karpo",bins,&calls,false,false,10),1});
  five.push_back({std::make_unique<Member>("d3u",bins,&calls,false,false,10),1});
  calls.clear();
  runner = reax::CreateRunner(std::move(five));
  Check(!runner->Decide(many).find("provenance")->find("trace"));
  for (const auto& call : calls) Check(call.rfind("trace:", 0) != 0);
  Throws([&]{ const std::array<float, 2> two{1, 2};
              (void)reax::WriteTraceArray(traces, "bad.f32", two, {3}); });
  ::unsetenv("REAX_TRACE_DIR");

  // Component mode: one member, per-request refusals keep the session alive.
  Check(reax::ComponentModelId("d3u", false) == "reax14-component-d3u-reference");
  Check(reax::ComponentModelId("utopia", true) == "reax14-component-utopia-q8");
  calls.clear();
  auto component = reax::CreateComponentRunner(
      std::make_unique<Member>("karpo",k,&calls,false,false,77), reax::Precision::kReference16, false);
  Check(component->ModelId() == "reax14-component-karpo-reference");
  result = component->Decide(request);
  Check(result.member_str("model") == "reax14-component-karpo-reference");
  provenance = result.find("provenance");
  Check(provenance->member_str("component") == "karpo");
  Check(provenance->member_str("coverage") == "component");
  Check(!provenance->find("qualified")->as_bool());
  Check(provenance->find("parts")->find("karpo")->member_size("tokens") == 77);
  Near(provenance->find("weights_used")->member_double("karpo"),1);
  Near(provenance->find("part_probabilities")->find("karpo")->find("q")->member_double("z"),0.8);
  Near(result.find("answers")->find("q")->find("probabilities")->member_double("z"),0.8);
  Check(result.find("answers")->find("q")->member_str("choice") == "z");
  Check(provenance->find("resident")->is_null());
  auto refused = Json(R"({"state":"text","refuse":true,"questions":{"q":{"type":"noul"}}})");
  result = component->Decide(refused);
  Check(!result.find("answers"));
  Check(result.find("error")->member_str("type") == "unsupported");
  Check(result.find("provenance")->find("parts")->find("karpo")->member_str("status") == "unsupported");
  result = component->Decide(Json(R"({"state":"x","questions":{"q":{"type":"score","criteria":["one"]}}})"));
  Check(result.find("error") != nullptr);
  result = component->Decide(request);
  Check(result.find("answers") != nullptr);
  Check(calls == std::vector<std::string>{"plan:karpo","run:karpo","plan:karpo","plan:karpo","run:karpo"});
  component = reax::CreateComponentRunner(
      std::make_unique<Member>("d3u",d,&calls,false,true), reax::Precision::kD3Q8Candidate, true);
  Check(component->ModelId() == "reax14-component-d3u-q8");
  Throws([&]{ component->Decide(request); });
  ::setenv("REAX_TRACE_DIR", traces.c_str(), 1);
  calls.clear();
  component = reax::CreateComponentRunner(
      std::make_unique<Member>("utopia",u,&calls,false,false,4096), reax::Precision::kReference16, false);
  result = component->Decide(request);
  Check(result.find("provenance")->find("trace") != nullptr);
  Check(calls.back() == "trace:utopia");
  ::unsetenv("REAX_TRACE_DIR");
  std::filesystem::remove_all(traces);
  std::cout << "REAX core checks passed\n";
}
