// SPDX-License-Identifier: MIT
// Development only: the REAX_DEV build's decision probe and resolver.
#include "dev/profiles.hpp"
#include "release_layout.hpp"

namespace reax::dev {
bool Probe(std::string_view model_root) {
  return ProbeReleaseRoot(model_root) || ProbeProfile(model_root);
}
bool Resolve(std::string_view model_root, std::string* error) {
  return ProbeReleaseRoot(model_root) ? ResolveReleaseRoot(model_root, error)
                                      : ResolveProfile(model_root, error);
}
}  // namespace reax::dev
