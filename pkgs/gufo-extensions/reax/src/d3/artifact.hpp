// SPDX-License-Identifier: MIT
#pragma once
#include <gufo/ext/gguf_reader.hpp>
#include <string_view>
#include <vector>

namespace reax::d3 {
enum class ArtifactPrecision { kReference16, kQ8Candidate };
// CPU-only complete text tensor, precision and provenance validation.
// Candidate mode is explicit: selected backbone matrices are Q8_0 while the
// embedding, alpha/beta/SSM output and every F32 control/readout stay exact.
void ValidateArtifact(const gufo::core::GgufReader& reader,
    ArtifactPrecision precision = ArtifactPrecision::kReference16);
std::vector<std::uint64_t> IntegerMetadata(
    const gufo::core::GgufReader& reader, std::string_view key);
}  // namespace reax::d3
