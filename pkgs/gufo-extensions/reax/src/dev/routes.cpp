// SPDX-License-Identifier: MIT
// Development only: GGUF ensemble and component profile routes, formerly in
// src/provider.cpp.
#include "dev/routes.hpp"

#include <algorithm>
#include <stdexcept>

#include <gufo/ext/gguf_reader.hpp>

#include "d3/member.hpp"
#include "d3/source.hpp"
#include "dev/component_runner.hpp"
#include "dev/trace_env.hpp"
#include "gemma/member.hpp"
#include "gemma/source.hpp"
#include "pass_arena.hpp"
#include "profile.hpp"

namespace reax::dev {
namespace {
// As in the release route (src/provider.cpp).
constexpr std::size_t kLoadThreads = 16;

std::shared_ptr<const gufo::core::GgufReader> OpenGguf(const std::filesystem::path& path) {
  std::string error;
  auto reader = gufo::core::GgufReader::OpenFile(path.string(), &error);
  if (!reader) throw std::runtime_error(error);
  return std::shared_ptr<const gufo::core::GgufReader>(std::move(reader));
}
// A profile part is a converted GGUF, or an official part directory read as
// released (the release route's loaders).
std::shared_ptr<const gemma::WeightSource> GemmaSource(const PartArtifact& part,
                                                       gemma::GemmaPart which) {
  if (part.directory()) return gemma::OpenPartSource(part.weights, which, {kLoadThreads});
  return gemma::OpenGgufSource(OpenGguf(part.weights), which);
}
std::shared_ptr<const d3::WeightSource> D3Source(const PartArtifact& part,
                                                 d3::ArtifactPrecision precision) {
  if (part.directory()) {
    // The part directory provides the conservative Q8_0 map only.
    if (precision != d3::ArtifactPrecision::kQ8Candidate)
      throw std::invalid_argument("part-d3u loads as Q8_0; use a D3 Q8 precision policy");
    return d3::OpenPartSource(part.weights, {kLoadThreads});
  }
  return d3::OpenGgufSource(OpenGguf(part.weights), precision);
}
}  // namespace

std::unique_ptr<gufo::ext::DecisionRunner> CreateNativeRunner(
    const gufo::ext::DecisionRunnerOptions& options) {
  const auto profile = ReadProfile(options.model_root);
  const auto gemma_context = static_cast<std::uint32_t>(
      std::min<std::size_t>(32768, options.maximum_context_tokens));
  const auto d3_context = std::min<std::size_t>(100000, options.maximum_context_tokens);
  if (!profile.component.empty()) {
    // Diagnostic component mode: one resident member, weights uploaded once
    // per process at the first request; its engine owns the pass workspace.
    const bool q8 = ComponentUsesQ8(profile.component, profile.precision);
    std::unique_ptr<Member> member;
    if (profile.component == "d3u") {
      member = d3::CreateMember(D3Source(profile.d3u,
          q8 ? d3::ArtifactPrecision::kQ8Candidate : d3::ArtifactPrecision::kReference16),
          d3_context, true);
    } else {
      const bool utopia = profile.component == "utopia";
      const auto& part = utopia ? profile.utopia : profile.karpo;
      member = gemma::CreateMember(profile.component,
          GemmaSource(part, utopia ? gemma::GemmaPart::kUtopia : gemma::GemmaPart::kKarpo),
          ReadJsonFile(part.decision_config), gemma_context,
          q8 ? gemma::ArtifactPrecision::kQ8Candidate : gemma::ArtifactPrecision::kReference16,
          true);
    }
    return CreateComponentRunner(std::move(member), profile.precision, q8);
  }
  // The ensemble, through the release runner. With "resident": true the
  // members load at creation and share the runner's pass arena, as in the
  // release route; otherwise each member keeps one scoped engine per Run
  // (three reference-precision GGUFs do not fit on the device together).
  const bool resident = profile.resident;
  std::vector<WeightedMember> members;
  members.push_back({gemma::CreateMember("utopia",
      GemmaSource(profile.utopia, gemma::GemmaPart::kUtopia),
      ReadJsonFile(profile.utopia.decision_config), gemma_context,
      profile.precision == Precision::kUDQ8Candidate
          ? gemma::ArtifactPrecision::kQ8Candidate
          : gemma::ArtifactPrecision::kReference16, resident), 1.0});
  members.push_back({gemma::CreateMember("karpo",
      GemmaSource(profile.karpo, gemma::GemmaPart::kKarpo),
      ReadJsonFile(profile.karpo.decision_config), gemma_context,
      gemma::ArtifactPrecision::kReference16, resident), 1.0});
  members.push_back({d3::CreateMember(D3Source(profile.d3u,
      profile.precision != Precision::kReference16
          ? d3::ArtifactPrecision::kQ8Candidate
          : d3::ArtifactPrecision::kReference16), d3_context, resident), 1.0});
  Ensemble ensemble;
  ensemble.model_id = EnsembleModelId(profile.precision);
  ensemble.precision = std::string(PrecisionName(profile.precision));
  ensemble.arithmetic = EnsembleArithmetic(profile.precision);
  // What this profile adds to its precision policy: residency, and members
  // read from official part directories (Karpo then runs packed NVFP4).
  ensemble.settings = Value::object();
  ensemble.settings["resident"] = resident;
  Value sources = Value::object();
  sources["utopia"] = profile.utopia.directory() ? "part-directory-q8-at-load" : "gguf";
  sources["karpo"] = profile.karpo.directory() ? "part-directory-packed-nvfp4" : "gguf";
  sources["d3u"] = profile.d3u.directory() ? "part-directory-q8-at-load" : "gguf";
  ensemble.settings["sources"] = std::move(sources);
  RunnerResources resources;
  resources.arena = CreateDevicePassArena();
  resources.memory = &QueryLiveMemory;
  resources.diagnostics = TraceHook();
  return CreateRunner(std::move(members), std::move(ensemble), std::move(resources));
}
}  // namespace reax::dev
