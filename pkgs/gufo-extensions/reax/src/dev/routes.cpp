// SPDX-License-Identifier: MIT
// Development only: GGUF ensemble and component profile routes, formerly in
// src/provider.cpp.
#include "dev/routes.hpp"

#include <algorithm>
#include <stdexcept>

#include "d3/member.hpp"
#include "dev/component_runner.hpp"
#include "dev/trace_env.hpp"
#include "gemma/member.hpp"
#include "pass_arena.hpp"
#include "profile.hpp"

namespace reax::dev {
std::unique_ptr<gufo::ext::DecisionRunner> CreateNativeRunner(
    const gufo::ext::DecisionRunnerOptions& options) {
  const auto profile = ReadProfile(options.model_root);
  const auto gemma_context = static_cast<std::uint32_t>(
      std::min<std::size_t>(32768, options.maximum_context_tokens));
  const auto d3_context = std::min<std::size_t>(100000, options.maximum_context_tokens);
  if (!profile.component.empty()) {
    // Diagnostic component mode: one resident member, weights uploaded once
    // per process at the first request and sized for the declared context.
    const bool q8 = ComponentUsesQ8(profile.component, profile.precision);
    std::unique_ptr<Member> member;
    if (profile.component == "d3u") {
      member = d3::CreateMember(profile.d3u.weights.string(), d3_context,
          q8 ? d3::ArtifactPrecision::kQ8Candidate : d3::ArtifactPrecision::kReference16,
          true);
    } else {
      const auto& part = profile.component == "utopia" ? profile.utopia : profile.karpo;
      member = gemma::CreateMember(profile.component, part.weights.string(),
          ReadJsonFile(part.decision_config), gemma_context,
          q8 ? gemma::ArtifactPrecision::kQ8Candidate : gemma::ArtifactPrecision::kReference16,
          true);
    }
    return CreateComponentRunner(std::move(member), profile.precision, q8);
  }
  // The GGUF ensemble. Members keep their as-built lifetime (an engine per
  // Run) until they implement residency; the runner is the release runner.
  std::vector<WeightedMember> members;
  members.push_back({gemma::CreateMember("utopia", profile.utopia.weights.string(),
      ReadJsonFile(profile.utopia.decision_config), gemma_context,
      profile.precision == Precision::kUDQ8Candidate
          ? gemma::ArtifactPrecision::kQ8Candidate
          : gemma::ArtifactPrecision::kReference16), 1.0});
  members.push_back({gemma::CreateMember("karpo", profile.karpo.weights.string(),
      ReadJsonFile(profile.karpo.decision_config), gemma_context), 1.0});
  members.push_back({d3::CreateMember(profile.d3u.weights.string(), d3_context,
      profile.precision != Precision::kReference16
          ? d3::ArtifactPrecision::kQ8Candidate
          : d3::ArtifactPrecision::kReference16), 1.0});
  Ensemble ensemble;
  ensemble.model_id = EnsembleModelId(profile.precision);
  ensemble.precision = std::string(PrecisionName(profile.precision));
  ensemble.arithmetic = EnsembleArithmetic(profile.precision);
  RunnerResources resources;
  resources.arena = CreateDevicePassArena();
  resources.memory = &QueryLiveMemory;
  resources.diagnostics = TraceHook();
  return CreateRunner(std::move(members), std::move(ensemble), std::move(resources));
}
}  // namespace reax::dev
