#pragma once
#include <gufo/ext/asr.hpp>
#include <string_view>
namespace gufo::models::vibevoice {
// Strict native JSON preservation: no repair, word alignment or speaker
// filling.
void ParseTranscript(std::string_view plain_decoded, double duration,
                     ext::TranscriptionResult* result);
// Only complete JSON object prefixes are exposed while generation continues.
// A malformed/incomplete suffix is left pending, never repaired into evidence.
std::string CompletePrefixText(std::string_view plain_decoded);
}  // namespace gufo::models::vibevoice
