// SPDX-License-Identifier: MIT
#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <optional>
#include <string>
#include <string_view>

namespace reax {
// The released model: the official decisionmodels/REAX-1.4 snapshot that
// `gufo model install` places in one directory (models.lock.json), read in
// its original files.
inline constexpr std::string_view kReleaseRepository = "decisionmodels/REAX-1.4";
inline constexpr std::string_view kReleaseRevision =
    "5fe7ccea482bc7d63c65296eae1df5763ce04564";
// The model ID and artifact key the provider registers (extension.json).
inline constexpr std::string_view kReleaseModelId = "reax-1.4";
inline constexpr std::string_view kReleaseKey = "manifest:reax-1.4";

// The files that identify the snapshot, with their bytes and SHA-256 at
// kReleaseRevision (the same values models.lock.json pins).
struct ReleaseIdentityFile {
  std::string_view path;
  std::uint64_t bytes;
  std::string_view sha256;
};
inline constexpr std::array<ReleaseIdentityFile, 4> kReleaseIdentity{{
    {"UPSTREAMS.json", 694,
     "f899b44bdc486f6bb0aabfe94c5f5907499acc412fa8139c63520055334d62ed"},
    {"part-utopia/decision_config.json", 4602,
     "9a4502700d4aca2d277d177d45d886c5e7525c71e5c483bba77f115b4a7f13af"},
    {"part-karpo/decision_config.json", 4602,
     "9a4502700d4aca2d277d177d45d886c5e7525c71e5c483bba77f115b4a7f13af"},
    {"part-d3u/decision_config.json", 9093,
     "607d50a77332e19b45bb014f0ca3749b78f64a147d016bdec61f40167d08f784"},
}};

struct ReleaseLayout {
  std::filesystem::path root;
  // part-utopia, part-karpo and part-d3u under root.
  std::filesystem::path utopia, karpo, d3u;
  std::string revision;
};

// Reads only small metadata (never weight bytes): UPSTREAMS.json must name
// exactly the five pinned upstream revisions, each part directory must hold
// the decision_config.json of its kind, and the identity files must have
// their pinned sizes. Throws std::invalid_argument naming the first mismatch.
ReleaseLayout ReadRelease(const std::filesystem::path& model_root);
// The same, as the decision probe: no layout when anything differs.
std::optional<ReleaseLayout> ProbeRelease(const std::filesystem::path& model_root);
// Compares the identity files' SHA-256 (from `sha256_file`, a lowercase hex
// digest of one file) with kReleaseIdentity. Throws std::invalid_argument.
void VerifyReleaseIdentity(
    const ReleaseLayout& layout,
    const std::function<std::string(const std::filesystem::path&)>& sha256_file);

// The decision provider's probe and resolver for the release route. The
// resolver also verifies kReleaseIdentity with Gufo's SHA-256; it is defined
// in src/extension.cpp.
bool ProbeReleaseRoot(std::string_view model_root);
bool ResolveReleaseRoot(std::string_view model_root, std::string* error);
}  // namespace reax
