// SPDX-License-Identifier: MIT
// Development only: layer traces, enabled by the REAX_TRACE_DIR environment
// variable (src/dev/TRACES.md).
#pragma once

#include <cstddef>
#include <filesystem>
#include <memory>
#include <span>
#include <string>
#include <vector>

#include "core.hpp"

namespace reax::dev {
// Traces are explicit diagnostics: off unless REAX_TRACE_DIR is set, and only
// for requests of at most kTraceQuestions questions whose member plan has at
// most kTraceTokens official tokens.
inline constexpr std::size_t kTraceQuestions = 4;
inline constexpr std::size_t kTraceTokens = 4096;

// One request's trace scope: decides which planned members are traced, makes
// one fresh directory per traced request, marks their plans and writes the
// top index at Finish. Null when the request is not traced.
std::unique_ptr<RequestDiagnostics> TraceRequest(
    const Value& request, std::span<const Question> questions,
    std::span<const PlannedPart> parts);
// TraceRequest as the ensemble runner's diagnostics hook.
DiagnosticsHook TraceHook();

// Raw little-endian float32 (C order) diagnostic arrays: writes values to
// directory/file and returns its index entry {"file", "dtype", "shape"}.
Value WriteTraceArray(const std::filesystem::path& directory,
                      const std::string& file, std::span<const float> values,
                      const std::vector<std::size_t>& shape);
void WriteTraceIndex(const std::filesystem::path& directory, const Value& index);
// A member's TraceSink over a fresh directory: Array writes raw files there,
// Index writes index.json with the part schema reax14-native-trace-part-v1.
std::shared_ptr<TraceSink> DirectoryTraceSink(const std::filesystem::path& directory);
}  // namespace reax::dev
