// SPDX-License-Identifier: MIT
#pragma once

#include <filesystem>
#include <string>
#include <string_view>

#include "core.hpp"

namespace reax {
inline constexpr std::string_view kReleaseRevision =
    "5fe7ccea482bc7d63c65296eae1df5763ce04564";
inline constexpr std::string_view kProfileSchema = "reax14-native-reference-v1";
struct PartArtifact {
  std::filesystem::path weights;
  std::filesystem::path decision_config;
};
struct NativeProfile {
  std::filesystem::path path;
  Precision precision = Precision::kReference16;
  PartArtifact utopia, karpo, d3u;
};
Value ReadJsonFile(const std::filesystem::path& path);
NativeProfile ReadProfile(const std::filesystem::path& path);
bool ProbeProfile(std::string_view path);
bool ResolveProfile(std::string_view path, std::string* error);
}  // namespace reax
