// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "core.hpp"
#include "decision_contract.hpp"
#include "source.hpp"
namespace reax::gemma {
// CPU-only construction and planning over `source`: an official part
// directory (OpenPartSource, the release route) or a converted GGUF
// (OpenGgufSource, development only). `decision_config` is the part's
// decision sidecar, bound to the source's trained head.
//
// A resident member uploads its weights once (Load(), or the first Run) and
// keeps them for its lifetime. Under a runner it takes each pass from the
// runner's PassAllocator, exactly Engine::PassBytes of the plan's capacity,
// on every Run; without one (the development component runner) the engine
// owns a workspace that grows with the requests. A non-resident member
// instead loads a scoped engine inside every Run and releases it before
// another member runs.
[[nodiscard]] std::unique_ptr<Member> CreateMember(
    std::string name, std::shared_ptr<const WeightSource> source,
    const Value& decision_config, std::uint32_t maximum_tokens = 4096,
    ArtifactPrecision precision = ArtifactPrecision::kReference16,
    bool resident = false);
} // namespace reax::gemma
