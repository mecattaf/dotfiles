// SPDX-License-Identifier: MIT
#include "core.hpp"

#include <cmath>
#include <functional>
#include <iostream>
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
           bool unsupported = false, bool fail = false)
      : name_(std::move(name)), result_(std::move(result)), calls_(calls),
        unsupported_(unsupported), fail_(fail) {}
  std::string Name() const override { return name_; }
  std::unique_ptr<reax::MemberPlan> Plan(const reax::Value&) override {
    calls_->push_back("plan:" + name_);
    if (unsupported_) throw std::invalid_argument("too long");
    return std::make_unique<::Plan>();
  }
  reax::Value Run(const reax::MemberPlan&) override {
    calls_->push_back("run:" + name_);
    if (fail_) throw std::runtime_error("native member execution failed");
    return result_;
  }
private:
  std::string name_;
  reax::Value result_;
  std::vector<std::string>* calls_;
  bool unsupported_;
  bool fail_;
};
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
  std::cout << "REAX core checks passed\n";
}
