#include "runner.hpp"

#include <gufo/ext/generated/nemotron_transcribe_constants.hpp>
#include <gufo/ext/registry.hpp>

void nemotron_transcribe_register(gufo::ext::Registry&) {}

void nemotron_transcribe_provider_register(gufo::ext::Registry& registry) {
  namespace model = gufo::models::nemotron_transcribe;
  registry.AddProvider(
      gufo::ext::generated::extension_nemotron_transcribe::kProvider_nemotron_transcribe);
  registry.AddAsrProvider({.id = "nemotron-transcribe", .probe = &model::Probe,
                          .resolve = &model::Resolve, .create = nullptr,
                          .create_with_options = &model::CreateRunner});
}
