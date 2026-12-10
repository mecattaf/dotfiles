#pragma once

#include <gufo/ext/asr.hpp>

namespace gufo::models::nemotron_transcribe {
std::unique_ptr<ext::AsrRunner> CreateRunner(const ext::AsrRunnerOptions& options,
                                           std::string* error);
bool Probe(std::string_view model_root);
bool Resolve(std::string_view model_root, std::string* error);
}  // namespace gufo::models::nemotron_transcribe
