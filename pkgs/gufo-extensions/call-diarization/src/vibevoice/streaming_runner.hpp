#pragma once
#include <gufo/ext/asr.hpp>

namespace gufo::models::vibevoice_streaming {
bool Probe(std::string_view model_root);
bool Resolve(std::string_view model_root, std::string* error);
std::unique_ptr<ext::AsrRunner> CreateRunner(const ext::AsrRunnerOptions& options,
                                           std::string* error);
}  // namespace gufo::models::vibevoice_streaming
