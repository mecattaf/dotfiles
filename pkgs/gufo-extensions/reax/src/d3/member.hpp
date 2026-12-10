// SPDX-License-Identifier: MIT
#pragma once

#include "core.hpp"
#include "artifact.hpp"

#include <filesystem>
#include <memory>
#include <string>

namespace reax::d3 {
// Opens/memory-maps metadata and builds a tokenizer only; no HIP calls here.
// The engine is scoped to Run, so a full ensemble can load members in turn.
std::unique_ptr<reax::Member> CreateMember(std::string weights,
    std::size_t maximum_context_tokens,
    ArtifactPrecision precision = ArtifactPrecision::kReference16);
std::unique_ptr<gufo::ext::DecisionRunner> CreateComponentRunner(
    const gufo::ext::DecisionRunnerOptions& options, std::string* error);
}  // namespace reax::d3
