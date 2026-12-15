// SPDX-License-Identifier: MIT
// Development only: the single-member component runner.
#pragma once

#include <memory>
#include <string>
#include <string_view>

#include "core.hpp"
#include "dev/profiles.hpp"

namespace reax::dev {
// Diagnostic single-member runner (profile schema reax14-native-component-v1).
// The member should be resident so `gufo decide --jsonl` uploads its weights
// once. Responses mark provenance.component and are never qualified. Gufo
// 0.41.0 `decide --jsonl` ends the session on any provider exception, so a
// request this member's planner refuses (std::invalid_argument before Run) is
// answered with an "error" object instead; Run failures still propagate.
std::unique_ptr<gufo::ext::DecisionRunner> CreateComponentRunner(
    std::unique_ptr<Member> member, Precision precision, bool q8_artifact);
// reax14-component-<part>-reference or reax14-component-<part>-q8.
std::string ComponentModelId(std::string_view part, bool q8_artifact);
}  // namespace reax::dev
