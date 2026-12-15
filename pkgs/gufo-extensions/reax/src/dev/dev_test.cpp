// SPDX-License-Identifier: MIT
// Development only (REAX_DEV): the GGUF ensemble and component profiles, the
// component runner and REAX_TRACE_DIR layer traces, moved out of the
// release's core and profile tests.
#include "dev/component_runner.hpp"
#include "dev/profiles.hpp"
#include "dev/trace_env.hpp"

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
#include <stdexcept>
#include <vector>

namespace {
void Check(bool condition) {
  if (!condition) throw std::runtime_error("dev assertion failed");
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
    if (plan.trace) {
      calls_->push_back("trace:" + name_);
      const std::array<float, 6> values{1, 2, 3, 4, 5, 6};
      auto index = reax::Value::object();
      index["array"] = plan.trace->Array("a.f32", values, {2, 3});
      plan.trace->Index(index);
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
// Host stand-in for the device arena (never dereferenced).
class Arena final : public reax::PassArena {
public:
  void Begin(std::uint64_t bytes) override { size_ = TakeBytes(bytes); active_ = true; }
  void* Take(std::size_t bytes) override {
    if (!active_ || TakeBytes(bytes) > size_) throw std::runtime_error("arena");
    return nullptr;
  }
  void Reset() override {}
  void End() noexcept override { active_ = false; }
  reax::Value Describe() const override { return reax::Value::object(); }
private:
  std::uint64_t size_ = 0;
  bool active_ = false;
};
// The development GGUF ensemble route: the release runner with the reference
// precision's identity and the trace hook.
std::unique_ptr<gufo::ext::DecisionRunner> Ensemble(std::vector<reax::WeightedMember> members) {
  reax::Ensemble ensemble;
  ensemble.model_id = reax::dev::EnsembleModelId(reax::dev::Precision::kReference16);
  ensemble.precision = std::string(reax::dev::PrecisionName(reax::dev::Precision::kReference16));
  ensemble.arithmetic = reax::dev::EnsembleArithmetic(reax::dev::Precision::kReference16);
  reax::RunnerResources resources;
  resources.arena = std::make_unique<Arena>();
  resources.memory = [] { reax::LiveMemory live; live.free_bytes = std::uint64_t{1} << 40; return live; };
  resources.diagnostics = reax::dev::TraceHook();
  return reax::CreateRunner(std::move(members), std::move(ensemble), std::move(resources));
}
struct Scratch {
  std::filesystem::path path;
  Scratch() {
    std::array<char, 40> pattern{};
    const std::string name = "/tmp/reax-profile-test-XXXXXX";
    std::copy(name.begin(), name.end(), pattern.begin());
    const auto* made = mkdtemp(pattern.data());
    if (!made) throw std::runtime_error("cannot create profile test directory");
    path = made;
  }
  ~Scratch() { std::error_code error; std::filesystem::remove_all(path, error); }
};
reax::Value Good() {
  return gufo::json::parse(R"({
    "schema":"reax14-native-reference-v1",
    "release_revision":"5fe7ccea482bc7d63c65296eae1df5763ce04564",
    "precision":"sequential-16bit-reference",
    "parts":{
      "utopia":{"weights":"u.gguf","decision_config":"decision.json"},
      "karpo":{"weights":"k.gguf","decision_config":"decision.json"},
      "d3u":{"weights":"d.gguf"}
    }})");
}
void Save(const std::filesystem::path& path, const reax::Value& value) {
  std::ofstream(path, std::ios::binary) << value.dump();
}
}  // namespace

int main() {
  const auto request = Json(R"({"state":"text","questions":{"q":{"type":"choice","criteria":{"z":"last","a":"first"}}}})");
  const auto u = Json(R"({"q":{"a":0.6,"z":0.4}})");
  const auto k = Json(R"({"q":{"z":0.8,"a":0.2}})");
  const auto d = Json(R"({"q":{"a":0.4,"z":0.6}})");
  std::vector<std::string> calls;
  Check(reax::dev::EnsembleModelId(reax::dev::Precision::kD3Q8Candidate) == "reax14-native-d3-q8-candidate");
  Check(reax::dev::EnsembleModelId(reax::dev::Precision::kUDQ8Candidate) == "reax14-native-ud-q8-candidate");
  Check(reax::dev::PrecisionName(reax::dev::Precision::kUDQ8Candidate) == "sequential-ud-q8_0-candidate");
  // The development GGUF ensemble with the trace hook: no trace without
  // REAX_TRACE_DIR, and the superset provenance as before.
  ::unsetenv("REAX_TRACE_DIR");
  auto counted = [&] (std::size_t d3_tokens) {
    std::vector<reax::WeightedMember> members;
    members.push_back({std::make_unique<Member>("utopia",u,&calls,false,false,100),1});
    members.push_back({std::make_unique<Member>("karpo",k,&calls,false,false,101),1});
    members.push_back({std::make_unique<Member>("d3u",d,&calls,false,false,d3_tokens),1});
    return members;
  };
  calls.clear();
  auto runner = Ensemble(counted(5000));
  auto result = runner->Decide(request);
  Check(runner->ModelId() == "reax14-native-reference");
  Check(result.find("provenance")->member_str("precision") == "sequential-16bit-reference");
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
  runner = Ensemble(counted(5000));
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
  // The sink adds the part schema ahead of the member's own fields.
  Check(ReadJson(traced / "karpo" / "index.json").member_str("schema") ==
        "reax14-native-trace-part-v1");
  Check(ReadJson(traced / "karpo" / "index.json").members().front().first == "schema");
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
  runner = Ensemble(std::move(five));
  Check(!runner->Decide(many).find("provenance")->find("trace"));
  for (const auto& call : calls) Check(call.rfind("trace:", 0) != 0);
  Throws([&]{ const std::array<float, 2> two{1, 2};
              (void)reax::dev::WriteTraceArray(traces, "bad.f32", two, {3}); });
  ::unsetenv("REAX_TRACE_DIR");

  // Component mode: one member, per-request refusals keep the session alive.
  Check(reax::dev::ComponentModelId("d3u", false) == "reax14-component-d3u-reference");
  Check(reax::dev::ComponentModelId("utopia", true) == "reax14-component-utopia-q8");
  calls.clear();
  auto component = reax::dev::CreateComponentRunner(
      std::make_unique<Member>("karpo",k,&calls,false,false,77), reax::dev::Precision::kReference16, false);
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
  component = reax::dev::CreateComponentRunner(
      std::make_unique<Member>("d3u",d,&calls,false,true), reax::dev::Precision::kD3Q8Candidate, true);
  Check(component->ModelId() == "reax14-component-d3u-q8");
  Throws([&]{ component->Decide(request); });
  ::setenv("REAX_TRACE_DIR", traces.c_str(), 1);
  calls.clear();
  component = reax::dev::CreateComponentRunner(
      std::make_unique<Member>("utopia",u,&calls,false,false,4096), reax::dev::Precision::kReference16, false);
  result = component->Decide(request);
  Check(result.find("provenance")->find("trace") != nullptr);
  Check(calls.back() == "trace:utopia");
  ::unsetenv("REAX_TRACE_DIR");
  std::filesystem::remove_all(traces);
  {
  Scratch scratch;
  // GGUF ensemble and component profiles (parser-only fixtures).
  const auto profile = scratch.path / "profile.json";
  // These are parser-only fixtures, never model artifacts or GPU inputs.
  for (const auto* name : {"u.gguf", "k.gguf", "d.gguf", "decision.json"})
    std::ofstream(scratch.path / name).put('\0');
  Save(profile, Good());
  Check(reax::dev::ProbeProfile(profile.string()));
  const auto parsed = reax::dev::ReadProfile(profile);
  Check(parsed.utopia.weights == scratch.path / "u.gguf");
  Check(parsed.karpo.decision_config == scratch.path / "decision.json");
  Check(parsed.d3u.weights == scratch.path / "d.gguf");
  Check(parsed.precision == reax::dev::Precision::kReference16);
  auto candidate = Good();
  candidate["precision"] = "sequential-d3-q8_0-candidate";
  Save(profile, candidate);
  Check(reax::dev::ReadProfile(profile).precision == reax::dev::Precision::kD3Q8Candidate);
  candidate["precision"] = "sequential-ud-q8_0-candidate";
  Save(profile, candidate);
  Check(reax::dev::ReadProfile(profile).precision == reax::dev::Precision::kUDQ8Candidate);
  Check(!reax::dev::ProbeProfile((scratch.path / "d.gguf").string()));
  std::string error;
  auto wrong = Good();
  wrong["release_revision"] = "moving-main";
  Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Check(error.find("pinned REAX") != std::string::npos);
  wrong = Good(); wrong["precision"] = "unverified-fp8"; Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  wrong = Good(); wrong["parts"]["karpo"]["weights"] = "u.gguf"; Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Check(error.find("distinct") != std::string::npos);
  wrong = Good(); wrong["parts"]["utopia"]["decision_config"] = "missing.json";
  Save(profile, wrong);
  Check(reax::dev::ProbeProfile(profile.string()));
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Check(error.find("missing local model artifact") != std::string::npos);
  wrong = Good(); wrong["parts"]["extra"] = reax::Value::object(); Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Save(profile, Good());
  std::filesystem::resize_file(profile, 1024 * 1024 + 1);
  Check(!reax::dev::ProbeProfile(profile.string()));

  // Component profiles: exactly one member, the ensemble's artifact policy.
  using reax::dev::Precision;
  Check(!reax::dev::ComponentUsesQ8("utopia", Precision::kReference16));
  Check(reax::dev::ComponentUsesQ8("utopia", Precision::kUDQ8Candidate));
  Check(!reax::dev::ComponentUsesQ8("karpo", Precision::kReference16));
  Check(!reax::dev::ComponentUsesQ8("d3u", Precision::kReference16));
  Check(reax::dev::ComponentUsesQ8("d3u", Precision::kD3Q8Candidate));
  Check(reax::dev::ComponentUsesQ8("d3u", Precision::kUDQ8Candidate));
  bool refused = false;
  try { (void)reax::dev::ComponentUsesQ8("utopia", Precision::kD3Q8Candidate); } catch (const std::invalid_argument&) { refused = true; }
  Check(refused);
  refused = false;
  try { (void)reax::dev::ComponentUsesQ8("karpo", Precision::kUDQ8Candidate); } catch (const std::invalid_argument&) { refused = true; }
  Check(refused);
  auto component = [](const char* part, const char* precision) {
    auto value = Good();
    value["schema"] = "reax14-native-component-v1";
    value["precision"] = precision;
    auto parts = reax::Value::object();
    parts[part] = (*Good().find("parts")->find(part));
    value["parts"] = parts;
    return value;
  };
  Save(profile, component("d3u", "sequential-16bit-reference"));
  Check(reax::dev::ProbeProfile(profile.string()));
  auto single = reax::dev::ReadProfile(profile);
  Check(single.component == "d3u");
  Check(single.d3u.weights == scratch.path / "d.gguf");
  Check(single.utopia.weights.empty() && single.karpo.weights.empty());
  Save(profile, component("utopia", "sequential-ud-q8_0-candidate"));
  single = reax::dev::ReadProfile(profile);
  Check(single.component == "utopia" && single.precision == Precision::kUDQ8Candidate);
  Check(single.utopia.decision_config == scratch.path / "decision.json");
  Save(profile, component("karpo", "sequential-16bit-reference"));
  Check(reax::dev::ReadProfile(profile).karpo.weights == scratch.path / "k.gguf");
  Save(profile, component("d3u", "sequential-d3-q8_0-candidate"));
  Check(reax::dev::ResolveProfile(profile.string(), &error));
  Save(profile, component("karpo", "sequential-d3-q8_0-candidate"));
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Check(error.find("Karpo has no Q8") != std::string::npos);
  Save(profile, component("utopia", "sequential-d3-q8_0-candidate"));
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  wrong = component("d3u", "sequential-16bit-reference");
  wrong["parts"]["karpo"] = (*Good().find("parts")->find("karpo"));
  Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Check(error.find("exactly one") != std::string::npos);
  wrong = component("d3u", "sequential-16bit-reference");
  wrong["parts"] = reax::Value::object();
  wrong["parts"]["d3"] = (*Good().find("parts")->find("d3u"));
  Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  wrong = component("utopia", "sequential-16bit-reference");
  wrong["parts"]["utopia"] = (*Good().find("parts")->find("d3u"));
  Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Check(error.find("decision_config") != std::string::npos);
  wrong = component("d3u", "sequential-16bit-reference");
  wrong["release_revision"] = "moving-main";
  Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  // The ensemble schema still refuses a single member.
  wrong = component("d3u", "sequential-16bit-reference");
  wrong["schema"] = "reax14-native-reference-v1";
  Save(profile, wrong);
  Check(!reax::dev::ResolveProfile(profile.string(), &error));
  Check(reax::dev::ReadProfile([&] { Save(profile, Good()); return profile; }()).component.empty());
  }
  std::cout << "REAX development checks passed\n";
}
