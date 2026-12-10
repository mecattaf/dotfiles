#include "fake_sdk.hpp"
#include "../src/runner.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>
#include <stdexcept>

namespace {
void Require(bool condition, const char* message) {
  if (!condition) throw std::runtime_error(message);
}
}
int main() {
  try {
    using namespace gufo::models::nemotron_transcribe;
    gufo::ext::AsrRunnerOptions opts;
    opts.model_root = "/fake/model.gguf";
    opts.maximum_context_tokens = 32768;
    std::string error;
    if (const char* model = std::getenv("NEMOTRON_TRANSCRIBE_MODEL")) {
      Require(Probe(model), "qualified decoder metadata was not recognized");
      Require(Resolve(model, &error), "qualified decoder/encoder pair did not resolve");
    }
    fake_sdk::state.abi_version = 2;
    const int defaults_before = fake_sdk::state.default_factory_calls;
    Require(CreateRunner(opts, &error) == nullptr &&
            fake_sdk::state.default_factory_calls == defaults_before,
            "incompatible ABI entered a by-value default factory");
    fake_sdk::state.abi_version = 3;
    opts.provider_options[std::string(kSpeakerSegmentsOption)] = std::string("unknown");
    Require(CreateRunner(opts, &error) == nullptr &&
            fake_sdk::state.default_factory_calls == defaults_before,
            "invalid segment mode entered native model creation");
    opts.provider_options[std::string(kSpeakerSegmentsOption)] = std::int64_t(1);
    Require(CreateRunner(opts, &error) == nullptr,
            "mistyped segment mode entered native model creation");
    opts.provider_options.clear();
    auto runner = CreateRunner(opts, &error);
    Require(runner != nullptr, "fake runner creation failed");
    Require(fake_sdk::state.context == 32768 && fake_sdk::state.strict,
            "native context/strict GPU/speculation settings not forwarded");
    Require(runner->ModelId() == "nemotron-3.5-transcribe", "wrong model ID");
    Require(runner->BackendName() == "nemo-sdk-vulkan" && runner->MaximumNewTokens() == 65536 &&
            runner->MaximumAudioSeconds() == 3600,
            "provider capability mislabeled");
    std::vector<float> audio(16000, .1f);
    gufo::ext::TranscriptionRequest request;
    request.pcm16k = audio;
    request.max_new_tokens = 8192;
    request.language = "en";
    request.context = "specific name";
    std::vector<std::string> progress;
    request.on_text = [&](auto text) { progress.emplace_back(text); return true; };
    gufo::ext::TranscriptionResult result;
    Require(runner->Transcribe(request, {}, &result, &error), "complete result rejected");
    Require(fake_sdk::state.output_cap == 8192 && fake_sdk::state.language == "en" &&
            fake_sdk::state.instructions.find("specific name") != std::string::npos,
            "native token/language/context contract lost");
    Require(progress == std::vector<std::string>({"", "one", "one two"}),
            "native speaker-tag prefixes leaked into committed transcript progress");
    Require(result.segments.size() == 2 && result.segments[0].end > result.segments[1].start,
            "native activity overlap was lost");
    Require(result.segments[0].end == .65 && result.segments[1].end == 1 &&
            fake_sdk::state.postprocess_calls == 2,
            "default CallHome was not native, or native padding exceeded the audio");
    Require(result.words.size() == 3 && result.words[0].end > result.words[1].start,
            "native word overlap was lost");
    Require(result.segments[0].speaker == "slot:0" && result.words[0].speaker == "slot:0" &&
            !result.words[2].speaker, "speaker slots or unknown identity changed");
    Require(result.segment_timestamp_source == gufo::ext::TranscriptionTimestampSource::kNative &&
            result.word_timestamp_source == gufo::ext::TranscriptionTimestampSource::kForcedAlignment,
            "timestamp provenance mislabeled");
    Require(result.inference_provenance && result.inference_provenance->audio_encoder.execution_verified &&
            !result.inference_provenance->text_decoder.cpu_fallback, "verified provenance absent");
    Require(!result.incomplete && result.text == "one two three", "complete transcript lost");
    Require(result.generated_token_count == 7 && result.generated_ids.empty(),
            "native completion count lost or token IDs fabricated");
    const auto processed = result;
    opts.provider_options[std::string(kSpeakerSegmentsOption)] = std::string("native");
    auto native_runner = CreateRunner(opts, &error);
    const auto posterior_calls_before_native = fake_sdk::state.activity_calls;
    const auto postprocess_calls_before_native = fake_sdk::state.postprocess_calls;
    Require(native_runner && native_runner->Transcribe(request, {}, &result, &error) &&
            result.segments[0].end == .5 && result.segments[1].end == .7 &&
            fake_sdk::state.activity_calls == posterior_calls_before_native &&
            fake_sdk::state.postprocess_calls == postprocess_calls_before_native,
            "explicit native mode changed original intervals or entered postprocessing");
    Require(result.text == processed.text && result.decoded == processed.decoded &&
            result.generated_token_count == processed.generated_token_count &&
            result.words.size() == processed.words.size(),
            "activity mode changed lexical text, raw decoder evidence or token count");
    for (std::size_t i = 0; i < result.words.size(); ++i)
      Require(result.words[i].start == processed.words[i].start &&
              result.words[i].end == processed.words[i].end &&
              result.words[i].text == processed.words[i].text &&
              result.words[i].speaker == processed.words[i].speaker,
              "activity postprocessing changed native word streams");
    opts.provider_options[std::string(kSpeakerSegmentsOption)] = std::string("callhome");
    Require(CreateRunner(opts, &error) != nullptr, "explicit CallHome mode rejected");

    auto reject = [&](bool& flag) {
      flag = true;
      const auto accepted = runner->Transcribe(request, {}, &result, &error);
      flag = false;
      Require(!accepted, "malformed or failed postprocessing silently fell back to native activity");
    };
    reject(fake_sdk::state.probabilities_fail);
    reject(fake_sdk::state.invalid_probability);
    reject(fake_sdk::state.postprocess_fail);
    reject(fake_sdk::state.postprocess_invalid_bounds);
    reject(fake_sdk::state.postprocess_invalid_slot);
    reject(fake_sdk::state.postprocess_oversize);
    reject(fake_sdk::state.postprocess_grow);
    fake_sdk::state.posterior_frames = std::numeric_limits<std::int64_t>::max();
    Require(!runner->Transcribe(request, {}, &result, &error), "unbounded posterior allocated");
    fake_sdk::state.posterior_frames = 100;
    fake_sdk::state.posterior_speakers = 9;
    Require(!runner->Transcribe(request, {}, &result, &error), "invalid posterior speaker capacity accepted");
    fake_sdk::state.posterior_speakers = 8;
    fake_sdk::state.posterior_period = std::numeric_limits<double>::quiet_NaN();
    Require(!runner->Transcribe(request, {}, &result, &error), "nonfinite posterior cadence accepted");
    fake_sdk::state.posterior_period = .01;
    fake_sdk::state.posterior_frames = 0;
    Require(!runner->Transcribe(request, {}, &result, &error), "missing probabilities replaced existing activity");
    fake_sdk::state.posterior_frames = 100;
    fake_sdk::state.no_activity = true;
    Require(runner->Transcribe(request, {}, &result, &error) && result.incomplete &&
            result.segments.empty() && result.words.size() == 3 && result.text == processed.text &&
            result.decoded == processed.decoded && result.timestamp_failure_reason,
            "unavailable activity concealed partial status or discarded full lexical evidence");
    fake_sdk::state.no_activity = false;
    fake_sdk::state.generation_complete = false;
    fake_sdk::state.unaligned_words = 2;
    Require(runner->Transcribe(request, {}, &result, &error) && result.incomplete &&
            result.alignment_status == "partial" && result.unaligned_words == 2,
            "partial alignment or output-budget exhaustion hidden");
    fake_sdk::state.generation_complete = true;
    fake_sdk::state.unaligned_words = 0;
    fake_sdk::state.verified = false;
    Require(!runner->Transcribe(request, {}, &result, &error) && !result.inference_provenance,
            "unverified GPU execution accepted");
    fake_sdk::state.verified = true;
    fake_sdk::state.invalid_bounds = true;
    Require(!runner->Transcribe(request, {}, &result, &error), "invalid native timestamp accepted");
    fake_sdk::state.invalid_bounds = false;
    const int before = fake_sdk::state.calls;
    Require(!runner->Transcribe(request, [] { return true; }, &result, &error) &&
            fake_sdk::state.calls == before, "pre-cancelled call entered native inference");
    request.on_text = [](auto) { return false; };
    Require(!runner->Transcribe(request, {}, &result, &error) && error.find("cancelled") != std::string::npos,
            "callback cancellation swallowed");
    request.on_text = [](auto) -> bool { throw std::runtime_error("consumer disconnected"); };
    Require(!runner->Transcribe(request, {}, &result, &error) && error.find("cancelled") != std::string::npos,
            "consumer exception crossed the C callback boundary");
    request.max_new_tokens = 65537;
    const int calls_before_limit = fake_sdk::state.calls;
    Require(!runner->Transcribe(request, {}, &result, &error) && fake_sdk::state.calls == calls_before_limit,
            "unsupported output cap entered inference");
    request.max_new_tokens = 8192;
    audio[0] = std::numeric_limits<float>::quiet_NaN();
    Require(!runner->Transcribe(request, {}, &result, &error) && result.invalid_audio,
            "nonfinite PCM accepted");
    std::cout << "native SDK contract: overlap, provenance, limits, partial results and cancellation passed\n";
    return EXIT_SUCCESS;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return EXIT_FAILURE;
  }
}
