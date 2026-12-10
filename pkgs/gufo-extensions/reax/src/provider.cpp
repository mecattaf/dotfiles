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
    std::vector<WeightedMember> members;
    members.push_back({gemma::CreateMember("utopia", profile.utopia.weights.string(),
        ReadJsonFile(profile.utopia.decision_config), gemma_context), 1.0});
    members.push_back({gemma::CreateMember("karpo", profile.karpo.weights.string(),
        ReadJsonFile(profile.karpo.decision_config), gemma_context), 1.0});
    members.push_back({d3::CreateMember(profile.d3u.weights.string(),
        std::min<std::size_t>(100000, options.maximum_context_tokens)), 1.0});
    return CreateRunner(std::move(members));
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
