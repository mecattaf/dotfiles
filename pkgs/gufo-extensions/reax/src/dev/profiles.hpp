// SPDX-License-Identifier: MIT
// Development only (dotfiles tree, REAX_DEV=ON; never exported): the GGUF
// ensemble and component profiles used for qualification.
#pragma once

#include <filesystem>
#include <string>
#include <string_view>

#include "core.hpp"

namespace reax::dev {
inline constexpr std::string_view kProfileSchema = "reax14-native-reference-v1";
// Diagnostic single-member profile: the same fields with exactly one of
// utopia, karpo or d3u under "parts". Never a qualified ensemble.
inline constexpr std::string_view kComponentProfileSchema = "reax14-native-component-v1";

// An explicit GGUF artifact policy; neither candidate is numerically qualified.
enum class Precision { kReference16, kD3Q8Candidate, kUDQ8Candidate };
std::string_view PrecisionName(Precision precision);
// The ensemble runner's identity for a GGUF profile precision.
std::string EnsembleModelId(Precision precision);
std::string EnsembleArithmetic(Precision precision);

struct PartArtifact {
  std::filesystem::path weights;
  std::filesystem::path decision_config;
};
struct NativeProfile {
  std::filesystem::path path;
  Precision precision = Precision::kReference16;
  PartArtifact utopia, karpo, d3u;
  // Empty for the ensemble; otherwise the one member a component profile names.
  std::string component;
};
// The artifact policy a member runs under an ensemble precision, exactly as
// the ensemble applies it: Utopia is Q8 only under the U/D candidate, D3 under
// either candidate, Karpo never. A component profile must name a precision
// whose policy differs from the reference for that member, or the reference;
// other combinations are refused.
bool ComponentUsesQ8(std::string_view part, Precision precision);
// Relative paths resolve beside the profile.
NativeProfile ReadProfile(const std::filesystem::path& path);
bool ProbeProfile(std::string_view path);
bool ResolveProfile(std::string_view path, std::string* error);

// The development build's decision probe and resolver: the release directory
// (as in the release build) or a development profile.
bool Probe(std::string_view model_root);
bool Resolve(std::string_view model_root, std::string* error);
}  // namespace reax::dev
