// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "core.hpp"
#include "decision_contract.hpp"
namespace reax::gemma {
// CPU-only construction/planning; Run loads this member's native Gufo-backed
// engine, executes the immutable plan, and releases it before another member.
[[nodiscard]] std::unique_ptr<Member> CreateMember(
    std::string name, std::string model, const Value& decision_config,
    std::uint32_t maximum_tokens = 4096,
    ArtifactPrecision precision = ArtifactPrecision::kReference16);
} // namespace reax::gemma
