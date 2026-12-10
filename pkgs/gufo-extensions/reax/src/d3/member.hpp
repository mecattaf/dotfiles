// SPDX-License-Identifier: MIT
#pragma once

#include "core.hpp"
#include "artifact.hpp"

#include <filesystem>
#include <memory>
#include <string>

namespace reax::d3 {
// Opens/memory-maps metadata and builds a tokenizer only; no HIP calls here.
// By default the engine is scoped to Run, so a full ensemble can load members
// in turn. A resident member (component mode) allocates its engine for
// maximum_context_tokens at the first Run and keeps it for its lifetime.
std::unique_ptr<reax::Member> CreateMember(std::string weights,
    std::size_t maximum_context_tokens,
    ArtifactPrecision precision = ArtifactPrecision::kReference16,
    bool resident = false);
}  // namespace reax::d3
