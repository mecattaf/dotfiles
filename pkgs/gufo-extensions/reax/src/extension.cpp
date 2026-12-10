// SPDX-License-Identifier: MIT
#include <gufo/ext/decision.hpp>
#include <gufo/ext/registry.hpp>
#include "profile.hpp"

void reax_register([[maybe_unused]] gufo::ext::Registry& registry) {
#if !defined(ENGINE_ENABLE_HIP)
  registry.AddDecisionProvider({.id = "reax14", .probe = &reax::ProbeProfile,
      .resolve = &reax::ResolveProfile, .create = nullptr});
#endif
}
