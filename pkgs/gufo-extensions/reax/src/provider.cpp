// SPDX-License-Identifier: MIT
#include <gufo/ext/decision.hpp>
#include <gufo/ext/generated/reax_constants.hpp>
#include <gufo/ext/registry.hpp>

#include <algorithm>
#include <stdexcept>
#include <string>

#include "core.hpp"
#include "d3/member.hpp"
#include "gemma/member.hpp"
#include "pass_arena.hpp"
#include "profile.hpp"
#include "release_defaults.hpp"
#include "release_layout.hpp"
#if defined(REAX_DEV)
#include "dev/routes.hpp"  // development routes: dotfiles tree, REAX_DEV=ON
#endif

namespace reax {
namespace {
Ensemble ReleaseEnsemble() {
  Ensemble out;
  out.model_id = std::string(kReleaseModelId);
  out.precision = std::string(kReleasePrecision);
  out.arithmetic = std::string(kReleaseArithmetic);
  out.qualified = kReleaseQualified;
  out.settings = Value::object();
  out.settings["release"] =
      std::string(kReleaseRepository) + "@" + std::string(kReleaseRevision);
  out.settings["karpo_activations"] = std::string(KarpoActivationsName(kKarpoActivations));
  out.settings["gemma_prefix_reuse"] = kGemmaPrefixReuse;
  return out;
}

// The three members read their official part directories and stay resident
// for the runner's lifetime; their pass memory is the runner's shared arena.
std::unique_ptr<gufo::ext::DecisionRunner> CreateReleaseRunner(
    const gufo::ext::DecisionRunnerOptions& options) {
  const auto layout = ReadRelease(options.model_root);
  // Official split points need Gemma capacity up to 32,768 tokens and D3
  // single items up to 100,000; a smaller declared context caps both.
  const auto gemma_context = static_cast<std::uint32_t>(
      std::min<std::size_t>(32768, options.maximum_context_tokens));
  const auto d3_context = std::min<std::size_t>(100000, options.maximum_context_tokens);
  std::vector<WeightedMember> members;
  members.push_back({gemma::CreateMember("utopia", layout.utopia.string(),
      ReadJsonFile(layout.utopia / "decision_config.json"), gemma_context,
      gemma::ArtifactPrecision::kQ8Candidate, true), 1.0});
  members.push_back({gemma::CreateMember("karpo", layout.karpo.string(),
      ReadJsonFile(layout.karpo / "decision_config.json"), gemma_context,
      gemma::ArtifactPrecision::kReference16, true), 1.0});
  members.push_back({d3::CreateMember(layout.d3u.string(), d3_context,
      d3::ArtifactPrecision::kQ8Candidate, true), 1.0});
  RunnerResources resources;
  resources.arena = CreateDevicePassArena();
  resources.memory = &QueryLiveMemory;
  return CreateRunner(std::move(members), ReleaseEnsemble(), std::move(resources));
}
}  // namespace

std::unique_ptr<gufo::ext::DecisionRunner> CreateNativeRunner(
    const gufo::ext::DecisionRunnerOptions& options, std::string* error) {
  try {
    if (options.maximum_context_tokens == 0)
      throw std::invalid_argument("REAX needs an explicit positive context capacity");
#if defined(REAX_DEV)
    if (!ProbeRelease(options.model_root)) return dev::CreateNativeRunner(options);
#endif
    return CreateReleaseRunner(options);
  } catch (const std::exception& exception) {
    if (error) *error = exception.what();
    return nullptr;
  }
}
}  // namespace reax

void reax_provider_register(gufo::ext::Registry& registry) {
  registry.AddProvider(gufo::ext::generated::extension_reax::kProvider_reax14);
#if defined(REAX_DEV)
  registry.AddDecisionProvider({.id = "reax14", .probe = &reax::dev::Probe,
      .resolve = &reax::dev::Resolve, .create = &reax::CreateNativeRunner});
#else
  registry.AddDecisionProvider({.id = "reax14", .probe = &reax::ProbeReleaseRoot,
      .resolve = &reax::ResolveReleaseRoot, .create = &reax::CreateNativeRunner});
#endif
}
