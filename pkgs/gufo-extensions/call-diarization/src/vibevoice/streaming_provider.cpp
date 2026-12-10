#include <gufo/ext/generated/call_diarization_constants.hpp>
#include <gufo/ext/registry.hpp>

#include "streaming_runner.hpp"

void vibevoice_asr_streaming_provider_register(gufo::ext::Registry& registry) {
  namespace model = gufo::models::vibevoice_streaming;
  registry.AddProvider(gufo::ext::generated::extension_call_diarization::kProvider_vibevoice_asr_streaming);
  registry.AddAsrProvider({.id = "vibevoice-asr-streaming",
                          .probe = &model::Probe,
                          .resolve = &model::Resolve,
                          .create_with_options = &model::CreateRunner});
}
