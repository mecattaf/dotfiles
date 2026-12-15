// SPDX-License-Identifier: MIT
#include <gufo/ext/decision.hpp>
#include <gufo/ext/registry.hpp>
#include <gufo/ext/sha256.hpp>

#include <filesystem>
#include <string>

#include "release_layout.hpp"
#if defined(REAX_DEV)
#include "dev/profiles.hpp"  // development routes (REAX_DEV=ON); not in the release tree
#endif

namespace reax {
bool ResolveReleaseRoot(std::string_view model_root, std::string* error) {
  try {
    const auto layout = ReadRelease(std::filesystem::path(model_root));
    VerifyReleaseIdentity(layout, [](const std::filesystem::path& file) {
      return gufo::crypto::Sha256FileHex(file);
    });
    return true;
  } catch (const std::exception& exception) {
    if (error) *error = exception.what();
    return false;
  }
}
}  // namespace reax

void reax_register([[maybe_unused]] gufo::ext::Registry& registry) {
#if !defined(ENGINE_ENABLE_HIP)
#if defined(REAX_DEV)
  registry.AddDecisionProvider({.id = "reax14", .probe = &reax::dev::Probe,
      .resolve = &reax::dev::Resolve, .create = nullptr});
#else
  registry.AddDecisionProvider({.id = "reax14", .probe = &reax::ProbeReleaseRoot,
      .resolve = &reax::ResolveReleaseRoot, .create = nullptr});
#endif
#endif
}
