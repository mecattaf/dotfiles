// SPDX-License-Identifier: MIT
#pragma once

#include "core.hpp"
#include "artifact.hpp"
#include "source.hpp"

#include <filesystem>
#include <memory>
#include <string>

namespace reax::d3 {
// Builds a tokenizer and checks the trained answer codes over `source`: the
// official part-d3u directory (OpenPartSource, the release route) or a
// converted GGUF (OpenGgufSource, development only). No HIP calls here.
//
// A resident member uploads its weights once (Load(), or the first Run) and
// keeps them for its lifetime. Under a runner it takes each pass from the
// runner's PassAllocator, exactly Engine::PassBytes of the plan's longest
// pack, on every Run; without one (the development component runner) the
// engine owns a workspace that grows with the requests. A non-resident member
// instead loads a scoped engine inside every Run, so a full ensemble can load
// members in turn.
std::unique_ptr<reax::Member> CreateMember(
    std::shared_ptr<const WeightSource> source,
    std::size_t maximum_context_tokens, bool resident = false);
}  // namespace reax::d3
