#pragma once
#include <gufo/ext/asr.hpp>
namespace gufo::models::vibevoice {
std::unique_ptr<ext::AsrRunner> CreateRunner(const ext::AsrRunnerOptions&,
                                             std::string* error);
bool Probe(std::string_view directory);
bool Resolve(std::string_view directory, std::string* error);
}  // namespace gufo::models::vibevoice
