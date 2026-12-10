#include "runner.hpp"

#include <gufo/ext/generated/call_diarization_constants.hpp>
#include <gufo/ext/registry.hpp>

void call_diarization_register(gufo::ext::Registry&) {}

void nemotron_transcribe_provider_register(gufo::ext::Registry& registry) {
  namespace model = gufo::models::nemotron_transcribe;
  registry.AddProvider(
      gufo::ext::generated::extension_call_diarization::kProvider_nemotron_transcribe);
  registry.AddAsrProvider({.id = "nemotron-transcribe", .probe = &model::Probe,
                          .resolve = &model::Resolve, .create = nullptr,
                          .create_with_options = &model::CreateRunner});
}
