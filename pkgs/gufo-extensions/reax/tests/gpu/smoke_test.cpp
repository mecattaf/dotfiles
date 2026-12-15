// SPDX-License-Identifier: MIT
// REAX GPU smoke test: the release provider loads the three members from an
// official REAX-1.4 snapshot and answers one request of each question type.
//
//   reax_gpu_smoke_test MODEL_ROOT
//
// MODEL_ROOT is the REAX_TEST_MODEL_ROOT cache variable; with an empty value
// the test exits 77 (ctest: skipped). Checks: the provider creates the
// runner, all three members answer, every distribution is finite and sums to
// 1, the choice is the most probable option, and a second request returns the
// same bits.
#include <gufo/ext/decision.hpp>
#include <gufo/ext/json.hpp>

#include <cmath>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>

namespace reax {
// Defined by the module's provider (src/provider.cpp).
std::unique_ptr<gufo::ext::DecisionRunner> CreateNativeRunner(
    const gufo::ext::DecisionRunnerOptions& options, std::string* error);
}  // namespace reax

namespace {
using Value = gufo::json::Value;

void Require(bool yes, const std::string& what) {
  if (!yes) throw std::runtime_error("smoke: " + what);
}

constexpr const char* kRequest = R"({
  "state": "Customer message: I changed my phone and the app no longer lets me sign in. Please help me get back into my account.",
  "questions": {
    "intent": {"type": "choice", "criteria": {
      "password": "The customer needs to reset or recover their sign-in credentials",
      "card": "The customer has a problem with a payment card",
      "transfer": "The customer asks about a bank transfer"}},
    "urgent": {"type": "noul", "instructions": "Is the customer asking for something time critical?"},
    "mood": {"type": "score", "criteria": ["very unhappy", "unhappy", "neutral", "happy", "very happy"]}
  }
})";

void CheckDistribution(const Value& question, const char* name) {
  if (const Value* noul = question.find("noul")) {
    const double x = noul->as_double();
    Require(std::isfinite(x) && x >= 0.0 && x <= 1.0, std::string(name) + " noul out of range");
    return;
  }
  const Value* p = question.find("probabilities");
  Require(p != nullptr, std::string(name) + " has no probabilities");
  double total = 0;
  std::size_t count = 0;
  for (const auto& [option, value] : p->members()) {
    (void)option;
    const double x = value.as_double();
    Require(std::isfinite(x) && x >= 0.0 && x <= 1.0, std::string(name) + " probability out of range");
    total += x;
    ++count;
  }
  Require(count >= 2 && std::abs(total - 1.0) < 1e-6, std::string(name) + " does not sum to 1");
}

std::uint64_t Bits(double x) {
  std::uint64_t u;
  std::memcpy(&u, &x, sizeof u);
  return u;
}
}  // namespace

int main(int argc, char** argv) {
  if (argc < 2 || std::string(argv[1]).empty()) {
    std::cout << "no model root (REAX_TEST_MODEL_ROOT); skipping\n";
    return 77;
  }
  try {
    gufo::ext::DecisionRunnerOptions options;
    options.model_root = argv[1];
    options.maximum_context_tokens = 4096;
    std::string error;
    auto runner = reax::CreateNativeRunner(options, &error);
    Require(runner != nullptr, "the provider did not create a runner: " + error);
    const Value request = gufo::json::parse(kRequest);
    const Value first = runner->Decide(request);
    const Value* answers = first.find("answers");
    Require(answers != nullptr, "no answers");
    for (const char* name : {"intent", "urgent", "mood"}) {
      const Value* answer = answers->find(name);
      Require(answer != nullptr, std::string("no answer for ") + name);
      CheckDistribution(*answer, name);
    }
    const Value* provenance = first.find("provenance");
    Require(provenance != nullptr && provenance->member_str("coverage") == "all",
            "the three members did not all answer");
    for (const char* part : {"utopia", "karpo", "d3u"})
      Require(provenance->find("parts")->find(part)->member_str("status") == "used",
              std::string(part) + " did not answer");
    // The most probable option is the choice.
    const Value& intent = *answers->find("intent");
    std::string best;
    double best_p = -1;
    for (const auto& [option, value] : intent.find("probabilities")->members())
      if (value.as_double() > best_p) { best_p = value.as_double(); best = option; }
    Require(intent.member_str("choice") == best, "the choice is not the most probable option");
    // A second request on the resident members returns the same bits.
    const Value second = runner->Decide(request);
    for (const char* name : {"intent", "urgent", "mood"}) {
      const Value* a = first.find("answers")->find(name);
      const Value* b = second.find("answers")->find(name);
      if (a->find("noul") != nullptr) {
        Require(Bits(a->find("noul")->as_double()) == Bits(b->find("noul")->as_double()),
                std::string(name) + " differs between two identical requests");
        continue;
      }
      a = a->find("probabilities");
      b = b->find("probabilities");
      for (const auto& [option, value] : a->members())
        Require(Bits(value.as_double()) == Bits(b->find(option)->as_double()),
                std::string(name) + " differs between two identical requests");
    }
    std::cout << "reax_gpu_smoke_test: ok (intent " << best << ", p " << best_p << ")\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << "reax_gpu_smoke_test: FAILED: " << e.what() << '\n';
    return 1;
  }
}
