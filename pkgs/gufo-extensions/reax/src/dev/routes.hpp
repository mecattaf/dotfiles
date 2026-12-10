// SPDX-License-Identifier: MIT
// Development only: the decision routes of the GGUF ensemble and component
// profiles (src/dev/profiles.hpp), built into the HIP provider.
#pragma once

#include <gufo/ext/decision.hpp>

#include <memory>

#include "dev/profiles.hpp"

namespace reax::dev {
// Builds the runner a development profile names. Throws on failure.
std::unique_ptr<gufo::ext::DecisionRunner> CreateNativeRunner(
    const gufo::ext::DecisionRunnerOptions& options);
}  // namespace reax::dev
