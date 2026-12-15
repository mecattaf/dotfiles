// SPDX-License-Identifier: MIT
#include "core.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <functional>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
constexpr std::uint64_t GiB = std::uint64_t{1} << 30;
void Check(bool condition, const char* what = "core assertion failed") {
  if (!condition) throw std::runtime_error(what);
}
void Near(double actual, double expected, double tolerance = 1e-12) {
  if (std::abs(actual - expected) > tolerance) throw std::runtime_error("numerical mismatch");
}
void Throws(const std::function<void()>& test) {
  try { test(); } catch (const std::exception&) { return; }
  throw std::runtime_error("expected refusal");
}
// A request failure: std::runtime_error, never the std::invalid_argument of a
// rejected request or a planner refusal.
void Fails(const std::function<void()>& test, const char* needle) {
  try {
    test();
  } catch (const std::invalid_argument&) {
    throw std::runtime_error("a failure surfaced as std::invalid_argument");
  } catch (const std::runtime_error& error) {
    if (std::string(error.what()).find(needle) == std::string::npos)
      throw std::runtime_error(std::string("unexpected failure: ") + error.what());
    return;
  }
  throw std::runtime_error("expected a request failure");
}
reax::Value Json(const char* text) { return gufo::json::parse(text); }
bool Has(const std::vector<std::string>& calls, const std::string& call) {
  return std::find(calls.begin(), calls.end(), call) != calls.end();
}

// Host stand-in for the device arena: addresses are never dereferenced.
class Arena final : public reax::PassArena {
public:
  explicit Arena(std::vector<std::string>* calls) : calls_(calls) {}
  void Begin(std::uint64_t bytes) override {
    if (active_) throw std::logic_error("arena Begin twice");
    calls_->push_back("begin:" + std::to_string(bytes));
    size_ = TakeBytes(bytes);
    mapped = size_;
    offset_ = 0;
    active_ = true;
    ++requests;
  }
  void* Take(std::size_t bytes) override {
    if (!active_) throw std::runtime_error("Take outside a request");
    const auto consumed = TakeBytes(bytes);
    if (consumed > size_ - offset_) throw std::runtime_error("arena overrun");
    void* pointer = kBase + offset_;
    offset_ += consumed;
    return pointer;
  }
  void Reset() override {
    calls_->push_back("reset");
    offset_ = 0;
  }
  void End() noexcept override {
    if (!active_) return;
    calls_->push_back("end");
    mapped = 0;
    active_ = false;
  }
  reax::Value Describe() const override {
    auto out = reax::Value::object();
    out["kind"] = "host-test";
    out["requests"] = requests;
    return out;
  }
  bool active() const { return active_; }
  static inline std::uint8_t* const kBase = reinterpret_cast<std::uint8_t*>(std::uintptr_t{1} << 40);
  std::uint64_t mapped = 0;
  std::size_t requests = 0;

private:
  std::vector<std::string>* calls_;
  std::uint64_t size_ = 0;
  std::uint64_t offset_ = 0;
  bool active_ = false;
};

struct Plan final : reax::MemberPlan {};
struct Behaviour {
  bool unsupported = false;
  int failures = 0;  // Run throws this many times, then succeeds
  std::size_t tokens = 0;
  std::uint64_t resident = 0;
  std::uint64_t pass = 0;
  bool load_fails = false;
  bool pass_throws = false;
  bool overrun = false;  // takes more than PassBytes
};
class Member final : public reax::Member {
public:
  Member(std::string name, reax::Value result, std::vector<std::string>* calls,
         Behaviour behaviour = {})
      : name_(std::move(name)), result_(std::move(result)), calls_(calls),
        behaviour_(behaviour) {}
  std::string Name() const override { return name_; }
  std::unique_ptr<reax::MemberPlan> Plan(const reax::Value& request) override {
    calls_->push_back("plan:" + name_);
    if (behaviour_.unsupported || request.find("refuse")) throw std::invalid_argument("too long");
    auto plan = std::make_unique<::Plan>();
    plan->tokens = behaviour_.tokens;
    return plan;
  }
  reax::Value Run(const reax::MemberPlan&) override {
    calls_->push_back("run:" + name_);
    if (behaviour_.pass != 0) {
      Check(allocator_ != nullptr, "member has no pass allocator");
      takes.push_back(allocator_->Take(behaviour_.pass + (behaviour_.overrun ? 1 : 0)));
    }
    if (behaviour_.failures > 0) {
      --behaviour_.failures;
      throw std::runtime_error("native member execution failed");
    }
    return result_;
  }
  std::uint64_t ResidentBytes() const override { return behaviour_.resident; }
  void Load() override {
    calls_->push_back("load:" + name_);
    if (behaviour_.load_fails) throw std::runtime_error("weights did not upload");
  }
  std::uint64_t PassBytes(const reax::MemberPlan&) const override {
    if (behaviour_.pass_throws) throw std::invalid_argument("above the workspace maximum");
    return reax::PassArena::TakeBytes(behaviour_.pass);
  }
  void SetPassAllocator(reax::PassAllocator* allocator) override {
    calls_->push_back("allocator:" + name_);
    allocator_ = allocator;
  }
  std::vector<void*> takes;

private:
  std::string name_;
  reax::Value result_;
  std::vector<std::string>* calls_;
  Behaviour behaviour_;
  reax::PassAllocator* allocator_ = nullptr;
};

reax::Ensemble TestEnsemble() {
  reax::Ensemble out;
  out.model_id = "reax-test";
  out.precision = "test-precision";
  out.arithmetic = "test arithmetic";
  out.settings = reax::Value::object();
  out.settings["karpo_activations"] = "a16";
  return out;
}
struct Rig {
  std::vector<std::string> calls;
  std::uint64_t free_bytes = 100 * GiB;
  Arena* arena = nullptr;
  int hooks = 0;
  int finished = 0;
  reax::RunnerResources Resources(bool hook = false) {
    reax::RunnerResources out;
    auto owned = std::make_unique<Arena>(&calls);
    arena = owned.get();
    out.arena = std::move(owned);
    out.memory = [this] {
      reax::LiveMemory live;
      live.free_bytes = free_bytes;
      live.detail = reax::Value::object();
      live.detail["test_free_bytes"] = free_bytes;
      return live;
    };
    if (hook) {
      struct Diagnostics final : reax::RequestDiagnostics {
        explicit Diagnostics(int* finished) : finished_(finished) {}
        void Finish(const std::string& model, const std::string&, reax::Value& provenance) override {
          ++*finished_;
          provenance["diagnostics"] = model;
        }
        int* finished_;
      };
      out.diagnostics = [this](const reax::Value&, std::span<const reax::Question>,
                               std::span<const reax::PlannedPart> parts) {
        ++hooks;
        Check(parts.size() <= 3 && !parts.empty());
        return std::make_unique<Diagnostics>(&finished);
      };
    }
    return out;
  }
};
}  // namespace

// Usage: core_test [core|admission]. `core` runs the pure decision arithmetic;
// `admission` runs the runner (creation, admission, arena, failure) sections.
// No argument runs both.
int main(int argc, char** argv) {
  using reax::Attention;
  const std::string mode = argc > 1 ? argv[1] : "";
  if (!mode.empty() && mode != "core" && mode != "admission") {
    std::cerr << "usage: core_test [core|admission]\n";
    return 2;
  }
  const bool run_core = mode != "admission";
  const bool run_admission = mode != "core";
  const auto request = Json(R"({"state":"text","questions":{"q":{"type":"choice","criteria":{"z":"last","a":"first"}}}})");
  const auto questions = reax::Questions(request);
  const auto u = Json(R"({"q":{"a":0.6,"z":0.4}})");
  const auto k = Json(R"({"q":{"z":0.8,"a":0.2}})");
  const auto d = Json(R"({"q":{"a":0.4,"z":0.6}})");
  const std::vector<reax::PartResult> parts{{"utopia",1,u},{"karpo",1,k},{"d3u",1,d}};
  if (run_core) {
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
  Check(reax::PassArena::TakeBytes(0) == 0);
  Check(reax::PassArena::TakeBytes(1) == reax::PassArena::kAlignment);
  Check(reax::PassArena::TakeBytes(4 * reax::PassArena::kAlignment) == 4 * reax::PassArena::kAlignment);

  }
  if (!run_admission) {
    std::cout << "REAX core checks passed\n";
    return 0;
  }

  // The resident release shape: weights as Config E (U 34, D 30, K 18 GiB),
  // passes as the 32,768-token Gemma and 24,576-token D3 design figures.
  const Behaviour utopia_b{.tokens = 100, .resident = 34 * GiB, .pass = 12 * GiB + 5};
  const Behaviour karpo_b{.tokens = 101, .resident = 18 * GiB, .pass = 12 * GiB};
  const Behaviour d3_b{.tokens = 5000, .resident = 30 * GiB, .pass = 7 * GiB};
  Rig rig;
  Member* members[3] = {};
  auto build = [&](Behaviour ub, Behaviour kb, Behaviour db) {
    std::vector<reax::WeightedMember> out;
    auto um = std::make_unique<Member>("utopia", u, &rig.calls, ub);
    auto km = std::make_unique<Member>("karpo", k, &rig.calls, kb);
    auto dm = std::make_unique<Member>("d3u", d, &rig.calls, db);
    members[0] = um.get(); members[1] = km.get(); members[2] = dm.get();
    out.push_back({std::move(um), 1});
    out.push_back({std::move(km), 1});
    out.push_back({std::move(dm), 1});
    return out;
  };

  // Creation: every member gets the arena, then loads, largest first.
  auto runner = reax::CreateRunner(build(utopia_b, karpo_b, d3_b), TestEnsemble(), rig.Resources(true));
  Check(rig.calls == std::vector<std::string>{"allocator:utopia", "allocator:karpo", "allocator:d3u",
                                              "load:utopia", "load:d3u", "load:karpo"},
        "load order is not largest first");
  Check(runner->ModelId() == "reax-test");
  Check(rig.arena->requests == 0 && rig.arena->mapped == 0, "creation must not map pass memory");

  // One request: plan all, admit the largest pass, run in order in one arena.
  rig.calls.clear();
  auto result = runner->Decide(request);
  const auto biggest = reax::PassArena::TakeBytes(12 * GiB + 5);
  Check(rig.calls == std::vector<std::string>{"plan:utopia", "plan:karpo", "plan:d3u",
                                              "begin:" + std::to_string(biggest),
                                              "run:utopia", "reset", "run:karpo", "reset",
                                              "run:d3u", "reset", "end"},
        "request order");
  Check(!rig.arena->active() && rig.arena->mapped == 0, "idle runner must hold weights only");
  Near(result.find("answers")->find("q")->find("probabilities")->member_double("z"), 0.6);
  Check(result.member_str("model") == "reax-test");
  const auto* provenance = result.find("provenance");
  Check(provenance->member_str("coverage") == "all");
  Check(provenance->member_str("precision") == "test-precision");
  Check(provenance->member_str("arithmetic") == "test arithmetic");
  Check(!provenance->find("qualified")->as_bool());
  Check(provenance->find("settings")->member_str("karpo_activations") == "a16");
  Check(provenance->member_str("diagnostics") == "reax-test");
  Check(rig.hooks == 1 && rig.finished == 1);
  for (const char* name : {"utopia", "karpo", "d3u"}) {
    const auto* part = provenance->find("parts")->find(name);
    Check(part->member_str("status") == "used");
    Check(part->find("plan_ms")->is_number() && part->find("run_ms")->is_number(), "timing provenance");
    Check(part->find("pass_bytes")->is_number(), "pass provenance");
    const auto* resident = provenance->find("resident")->find(name);
    Check(resident->find("load_ms")->is_number() && resident->find("order")->is_number(), "load provenance");
  }
  Check(provenance->find("parts")->find("utopia")->member_size("tokens") == 100);
  Check(provenance->find("parts")->find("d3u")->member_size("tokens") == 5000);
  Check(provenance->find("parts")->find("d3u")->member_double("pass_bytes") == static_cast<double>(7 * GiB));
  Check(provenance->find("resident")->find("utopia")->member_size("order") == 0);
  Check(provenance->find("resident")->find("d3u")->member_size("order") == 1);
  Check(provenance->find("resident")->find("karpo")->member_size("order") == 2);
  Check(provenance->find("resident")->find("karpo")->member_double("resident_bytes") == static_cast<double>(18 * GiB));
  Near(provenance->find("part_probabilities")->find("karpo")->find("q")->member_double("z"), 0.8);
  Near(provenance->find("weights_used")->member_double("d3u"), 1.0 / 3);
  const auto* admission = provenance->find("memory")->find("admission");
  Check(admission->member_double("need_bytes") == static_cast<double>(biggest + reax::kAdmissionMarginBytes));
  Check(admission->member_double("free_bytes") == static_cast<double>(100 * GiB));
  Check(admission->member_double("margin_bytes") == static_cast<double>(2 * GiB));
  Check(admission->find("readings")->find("test_free_bytes") != nullptr);
  Check(provenance->find("memory")->find("arena")->member_str("kind") == "host-test");
  // Members run one after another in the same memory.
  Check(members[0]->takes.back() == Arena::kBase && members[1]->takes.back() == Arena::kBase &&
        members[2]->takes.back() == Arena::kBase, "members share the arena");

  // The arena is reused by the next request: same addresses, mapped again.
  rig.calls.clear();
  result = runner->Decide(request);
  Check(rig.arena->requests == 2 && rig.arena->mapped == 0);
  Check(members[0]->takes.size() == 2 && members[0]->takes[1] == members[0]->takes[0], "arena reuse");
  Check(rig.calls.front() == "plan:utopia" && rig.calls.back() == "end");

  // Admission refusal: one byte short. The whole request fails before any
  // member runs and with no partial result; the next request is served.
  rig.free_bytes = biggest + reax::kAdmissionMarginBytes - 1;
  rig.calls.clear();
  const int hooks_before = rig.hooks;
  Fails([&] { (void)runner->Decide(request); }, "admission refused");
  Check(rig.calls == std::vector<std::string>{"plan:utopia", "plan:karpo", "plan:d3u"},
        "a refused request must not run or map anything");
  Check(rig.hooks == hooks_before, "a refused request is not traced");
  Check(!rig.arena->active() && rig.arena->mapped == 0);
  rig.free_bytes = biggest + reax::kAdmissionMarginBytes;
  rig.calls.clear();
  result = runner->Decide(request);
  Check(result.find("answers") != nullptr && Has(rig.calls, "run:d3u"), "the runner serves the next request");
  Near(result.find("answers")->find("q")->find("probabilities")->member_double("z"), 0.6);
  rig.free_bytes = 100 * GiB;

  // Partial coverage is unchanged: planner refusals drop members; admission
  // counts only the members that will run.
  Rig partial_rig;
  {
    std::vector<reax::WeightedMember> partial;
    partial.push_back({std::make_unique<Member>("utopia", u, &partial_rig.calls, Behaviour{.unsupported = true, .pass = 12 * GiB}), 1});
    partial.push_back({std::make_unique<Member>("karpo", k, &partial_rig.calls, Behaviour{.unsupported = true, .pass = 12 * GiB}), 1});
    partial.push_back({std::make_unique<Member>("d3u", d, &partial_rig.calls, Behaviour{.pass = 7 * GiB}), 1});
    auto partial_runner = reax::CreateRunner(std::move(partial), TestEnsemble(), partial_rig.Resources());
    result = partial_runner->Decide(request);
    provenance = result.find("provenance");
    Check(provenance->member_str("coverage") == "partial");
    Check(provenance->find("parts")->find("utopia")->member_str("status") == "unsupported");
    Check(provenance->find("parts")->find("utopia")->member_str("reason") == "too long");
    Near(result.find("answers")->find("q")->find("probabilities")->member_double("z"), 0.6);
    Check(provenance->find("memory")->find("admission")->member_double("need_bytes") ==
          static_cast<double>(7 * GiB + reax::kAdmissionMarginBytes));
    Near(provenance->find("weights_used")->member_double("d3u"), 1);
    // Nothing supported: a rejected request (std::invalid_argument), as before.
    bool rejected = false;
    try { (void)partial_runner->Decide(Json(R"({"state":"text","refuse":true,"questions":{"q":{"type":"noul"}}})")); }
    catch (const std::invalid_argument&) { rejected = true; }
    Check(rejected, "no supported member is a rejected request");
  }

  // A member's execution failure fails the request, ends the arena, and the
  // runner serves the next request.
  Rig failing;
  {
    std::vector<reax::WeightedMember> list;
    list.push_back({std::make_unique<Member>("utopia", u, &failing.calls, Behaviour{.pass = GiB}), 1});
    list.push_back({std::make_unique<Member>("karpo", k, &failing.calls, Behaviour{.pass = GiB}), 1});
    list.push_back({std::make_unique<Member>("d3u", d, &failing.calls, Behaviour{.failures = 1, .pass = GiB}), 1});
    auto failing_runner = reax::CreateRunner(std::move(list), TestEnsemble(), failing.Resources());
    failing.calls.clear();
    Fails([&] { (void)failing_runner->Decide(request); }, "execution failed");
    Check(failing.calls.back() == "end" && !failing.arena->active() && failing.arena->mapped == 0,
          "a failed request returns its pass memory");
    Check(failing_runner->Decide(request).find("answers") != nullptr);
  }

  // A member that cannot size its pass fails the request; it is never
  // turned into partial coverage.
  Rig sizing;
  {
    std::vector<reax::WeightedMember> list;
    list.push_back({std::make_unique<Member>("utopia", u, &sizing.calls, Behaviour{.pass_throws = true}), 1});
    list.push_back({std::make_unique<Member>("karpo", k, &sizing.calls), 1});
    list.push_back({std::make_unique<Member>("d3u", d, &sizing.calls), 1});
    auto sizing_runner = reax::CreateRunner(std::move(list), TestEnsemble(), sizing.Resources());
    sizing.calls.clear();
    Fails([&] { (void)sizing_runner->Decide(request); }, "cannot size its pass");
    Check(!Has(sizing.calls, "run:karpo") && !Has(sizing.calls, "begin:0"));
  }

  // A member taking more than its PassBytes fails the request.
  Rig overrun;
  {
    std::vector<reax::WeightedMember> list;
    list.push_back({std::make_unique<Member>("utopia", u, &overrun.calls, Behaviour{.pass = GiB, .overrun = true}), 1});
    list.push_back({std::make_unique<Member>("karpo", k, &overrun.calls), 1});
    list.push_back({std::make_unique<Member>("d3u", d, &overrun.calls), 1});
    auto overrun_runner = reax::CreateRunner(std::move(list), TestEnsemble(), overrun.Resources());
    Fails([&] { (void)overrun_runner->Decide(request); }, "arena overrun");
    Check(!overrun.arena->active());
  }

  // Creation fails when a load fails or does not fit; nothing is served.
  Rig load_fail;
  Fails([&] {
    std::vector<reax::WeightedMember> list;
    list.push_back({std::make_unique<Member>("utopia", u, &load_fail.calls, Behaviour{.resident = GiB}), 1});
    list.push_back({std::make_unique<Member>("karpo", k, &load_fail.calls, Behaviour{.resident = 3 * GiB, .load_fails = true}), 1});
    list.push_back({std::make_unique<Member>("d3u", d, &load_fail.calls, Behaviour{.resident = 2 * GiB}), 1});
    (void)reax::CreateRunner(std::move(list), TestEnsemble(), load_fail.Resources());
  }, "did not upload");
  Check(load_fail.calls.back() == "load:karpo" && !Has(load_fail.calls, "load:utopia"),
        "loads stop at the first failure, largest first");
  Rig load_room;
  load_room.free_bytes = 31 * GiB;
  Fails([&] {
    (void)reax::CreateRunner(build(utopia_b, karpo_b, d3_b), TestEnsemble(), load_room.Resources());
  }, "cannot load utopia");
  Check(!Has(load_room.calls, "load:utopia"), "a load that does not fit is not attempted");

  // Construction contract.
  Rig contract;
  Throws([&] {
    auto resources = contract.Resources();
    resources.arena.reset();
    (void)reax::CreateRunner(build({}, {}, {}), TestEnsemble(), std::move(resources));
  });
  Throws([&] {
    std::vector<reax::WeightedMember> list = build({}, {}, {});
    list[1].weight = 2;
    (void)reax::CreateRunner(std::move(list), TestEnsemble(), contract.Resources());
  });
  Throws([&] {
    std::vector<reax::WeightedMember> list = build({}, {}, {});
    list.pop_back();
    (void)reax::CreateRunner(std::move(list), TestEnsemble(), contract.Resources());
  });
  // Equal resident bytes keep the member order.
  Rig ties;
  {
    std::vector<reax::WeightedMember> list;
    for (const char* name : {"utopia", "karpo", "d3u"})
      list.push_back({std::make_unique<Member>(name, u, &ties.calls), 1});
    (void)reax::CreateRunner(std::move(list), TestEnsemble(), ties.Resources());
    Check(std::vector<std::string>(ties.calls.end() - 3, ties.calls.end()) ==
          std::vector<std::string>{"load:utopia", "load:karpo", "load:d3u"});
  }
  std::cout << "REAX core checks passed\n";
}
