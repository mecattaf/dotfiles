// SPDX-License-Identifier: MIT
#include <gufo/ext/decision.hpp>
#include <gufo/ext/generated/reax_constants.hpp>
#include <gufo/ext/registry.hpp>

#include <algorithm>
#include <stdexcept>

#include "core.hpp"
#include "d3/member.hpp"
#include "gemma/member.hpp"
#include "profile.hpp"

namespace reax {
std::unique_ptr<gufo::ext::DecisionRunner> CreateNativeRunner(
    const gufo::ext::DecisionRunnerOptions& options, std::string* error) {
  try {
    if (options.maximum_context_tokens == 0)
      throw std::invalid_argument("REAX needs an explicit positive context capacity");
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
    return CreateRunner(std::move(members), profile.precision);
  } catch (const std::exception& exception) {
    if (error) *error = exception.what();
    return nullptr;
  }
}
}  // namespace reax

void reax_provider_register(gufo::ext::Registry& registry) {
  registry.AddProvider(gufo::ext::generated::extension_reax::kProvider_reax14);
  registry.AddDecisionProvider({.id = "reax14", .probe = &reax::ProbeProfile,
      .resolve = &reax::ResolveProfile, .create = &reax::CreateNativeRunner});
}
