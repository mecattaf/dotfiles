#include <gufo/ext/generated/call_diarization_constants.hpp>
#include <gufo/ext/registry.hpp>

#include "runner.hpp"
void vibevoice_asr_provider_register(gufo::ext::Registry& registry) {
  namespace model = gufo::models::vibevoice;
  registry.AddProvider(gufo::ext::generated::extension_call_diarization::
                           kProvider_vibevoice_asr);
  registry.AddAsrProvider({.id = "vibevoice-asr",
                           .probe = &model::Probe,
                           .resolve = &model::Resolve,
                           .create_with_options = &model::CreateRunner});
}
