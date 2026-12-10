// SPDX-License-Identifier: MIT
#pragma once
#include <gufo/ext/gguf_reader.hpp>
#include <string_view>
#include <vector>

namespace reax::d3 {
// CPU-only complete text tensor, precision and provenance validation.
void ValidateArtifact(const gufo::core::GgufReader& reader);
std::vector<std::uint64_t> IntegerMetadata(
    const gufo::core::GgufReader& reader, std::string_view key);
}  // namespace reax::d3
