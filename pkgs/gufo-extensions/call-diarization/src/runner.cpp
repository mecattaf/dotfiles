#include "runner.hpp"

#include <gufo/ext/audio.hpp>
#include <gufo/ext/gguf_reader.hpp>
#include <nemo_speech/asr.h>
#include <nemo_speech/diar.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cctype>
#include <cmath>
#include <filesystem>
#include <limits>
#include <stdexcept>
#include <utility>

namespace gufo::models::nemotron_transcribe {
namespace {
using Clock = std::chrono::steady_clock;
constexpr std::string_view kDecoder =
    "NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-IQ4_NL.gguf";
constexpr std::string_view kSource =
    "nemo-speech.cpp:abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8:strict-scheduled-ops-v1";

bool Fail(std::string* error, std::string message) {
  if (error != nullptr)
    *error = std::move(message);
  return false;
}

std::filesystem::path DecoderPath(std::string_view root) {
  std::filesystem::path path(root);
  std::error_code ec;
  if (std::filesystem::is_directory(path, ec))
    path /= kDecoder;
  return path;
}

double Since(Clock::time_point start) {
  return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}

std::string Text(const char* value) { return value == nullptr ? "" : value; }

bool IsVulkan(std::string value) {
  std::transform(value.begin(), value.end(), value.begin(), [](unsigned char c) {
    return static_cast<char>(std::tolower(c));
  });
  return value.starts_with("vulkan");
}

struct CallState {
  const ext::TranscriptionRequest& request;
  const ext::CancellationCheck& cancelled;
  std::string cumulative;
  std::atomic<bool> stopped{false};
  // The SDK streams native speaker tags; Gufo's public progress stream is
  // plain transcript text. Hold a tag prefix until its final character so
  // committed SSE text never needs to be retracted. Final raw text is kept
  // separately in TranscriptionResult::decoded.
  std::string VisibleText() const {
    constexpr std::string_view open = "<spk:";
    std::string visible;
    for (std::size_t i = 0; i < cumulative.size();) {
      if (cumulative[i] == '<') {
        std::size_t prefix = 0;
        while (prefix < open.size() && i + prefix < cumulative.size() &&
               std::tolower(static_cast<unsigned char>(cumulative[i + prefix])) == open[prefix])
          ++prefix;
        if (i + prefix == cumulative.size() && prefix != 0)
          break;
        if (prefix == open.size()) {
          std::size_t end = i + prefix;
          while (end < cumulative.size() && cumulative[end] >= '0' && cumulative[end] <= '9')
            ++end;
          if (end == cumulative.size())
            break;
          if (end > i + prefix && cumulative[end] == '>') {
            i = end + 1;
            while (i < cumulative.size() && cumulative[i] == ' ')
              ++i;
            continue;
          }
        }
      }
      visible += cumulative[i++];
    }
    while (!visible.empty() && visible.back() == ' ')
      visible.pop_back();
    return visible;
  }
  static bool Cancel(void* data) noexcept {
    auto& state = *static_cast<CallState*>(data);
    try {
      return state.stopped.load() || (state.cancelled && state.cancelled());
    } catch (...) {
      state.stopped.store(true);
      return true;
    }
  }
  static bool OnText(void* data, const char* text, std::size_t length) noexcept {
    auto& state = *static_cast<CallState*>(data);
    try {
      if (Cancel(data))
        return false;
      state.cumulative.append(text, length);
      if (state.request.on_text && !state.request.on_text(state.VisibleText())) {
        state.stopped.store(true);
        return false;
      }
      return true;
    } catch (...) {
      state.stopped.store(true);
      return false;
    }
  }
};

struct DestroyRecognizer {
  void operator()(nemo_speech_asr_recognizer* value) const { nemo_speech_asr_destroy(value); }
};
struct DestroyResult {
  void operator()(nemo_speech_asr_result* value) const { nemo_speech_asr_result_destroy(value); }
};

class Runner final : public ext::AsrRunner {
public:
  explicit Runner(nemo_speech_asr_recognizer* recognizer, bool callhome)
      : recognizer_(recognizer), callhome_(callhome) {}
  std::string ModelId() const override { return "nemotron-3.5-transcribe"; }
  std::string BackendName() const override { return "nemo-sdk-vulkan"; }
  std::size_t MaximumNewTokens() const override { return 65536; }
  std::uint64_t MaximumAudioSeconds() const override { return 3600; }

  bool Transcribe(const ext::TranscriptionRequest& request,
                  const ext::CancellationCheck& cancelled,
                  ext::TranscriptionResult* result, std::string* error) override {
    if (result == nullptr)
      return Fail(error, "transcription result must not be null");
    *result = {};
    const auto started = Clock::now();
    struct FinishTiming {
      ext::TranscriptionResult& result;
      Clock::time_point started;
      ~FinishTiming() { result.timings.total_ms = Since(started); }
    } finish{*result, started};
    try {
      CallState state{request, cancelled, {}, false};
      if (CallState::Cancel(&state))
        return Fail(error, "transcription cancelled");
      if (request.wav.empty() == request.pcm16k.empty())
        return Fail(error, "Nemotron Transcribe needs exactly one audio source");
      if (request.max_new_tokens == 0 || request.max_new_tokens > MaximumNewTokens())
        return Fail(error, "max_new_tokens must be in [1, 65536]");

      const auto decode_started = Clock::now();
      std::vector<float> samples;
      std::uint32_t rate = 16000;
      if (!request.wav.empty()) {
        core::AudioLimits limits;
        limits.formats = core::AudioFormats::kAll;
        limits.max_seconds = MaximumAudioSeconds();
        limits.downmix_mono = true;
        try {
          auto decoded = core::DecodeAudio(request.wav, limits,
                                           [&] { return CallState::Cancel(&state); });
          rate = decoded.sample_rate;
          samples = std::move(decoded.samples);
        } catch (const core::AudioError& failure) {
          result->invalid_audio = failure.status() != core::AudioStatus::kStopped;
          throw;
        }
      } else {
        samples.assign(request.pcm16k.begin(), request.pcm16k.end());
      }
      if (samples.empty() || !std::all_of(samples.begin(), samples.end(),
                                         [](float sample) { return std::isfinite(sample); })) {
        result->invalid_audio = true;
        return Fail(error, "audio must contain finite samples");
      }
      if (rate != 16000)
        samples = core::Resample(samples, rate, 16000);
      if (samples.size() > MaximumAudioSeconds() * 16000) {
        result->invalid_audio = true;
        return Fail(error, "Nemotron Transcribe accepts at most one hour of audio");
      }
      result->sample_rate = 16000;
      result->audio_samples = samples.size();
      result->timings.decode_audio_ms = Since(decode_started);
      if (CallState::Cancel(&state))
        return Fail(error, "transcription cancelled");

      auto options = nemo_speech_asr_recognition_options_default();
      options.enable_word_time_offsets = true;
      options.enable_speaker_diarization = true;
      options.language_code = request.language ? request.language->c_str() : nullptr;
      options.max_output_tokens = request.max_new_tokens;
      options.is_cancelled = &CallState::Cancel;
      options.cancel_user_data = &state;
      options.on_text = &CallState::OnText;
      options.text_user_data = &state;
      std::string instruction;
      if (!request.context.empty()) {
        instruction =
            "Transcribe this audio. Include all spoken words and verbal fillers. Write numbers "
            "as spoken. Use no punctuation and no capitalization. Start every speaker turn "
            "with a speaker tag such as <spk:0>, <spk:1>, <spk:2>, etc.; assign one stable "
            "tag per speaker and keep speaker identities consistent. Output only the "
            "speaker-tagged transcript.";
        if (request.language)
          instruction += " Language code: " + *request.language + ".";
        instruction += " Context terms: " + request.context;
        options.instructions = instruction.c_str();
      }
      nemo_speech_asr_result* raw = nullptr;
      const auto status = nemo_speech_asr_recognize_f32(
          recognizer_.get(), &options, samples.data(), samples.size(), 16000, &raw);
      std::unique_ptr<nemo_speech_asr_result, DestroyResult> owned(raw);
      if (status != NEMO_SPEECH_ASR_OK)
        return Fail(error, status == NEMO_SPEECH_ASR_ERROR_CANCELLED
                               ? "transcription cancelled"
                               : "NeMo Speech SDK: " + Text(nemo_speech_asr_last_error()));
      if (CallState::Cancel(&state))
        return Fail(error, "transcription cancelled");
      if (!nemo_speech_asr_result_has_salm(raw))
        return Fail(error, "NeMo Speech SDK did not return native SALM details");

      const auto encoder_backend = Text(nemo_speech_asr_result_salm_encoder_backend(raw));
      const auto decoder_backend = Text(nemo_speech_asr_result_salm_decoder_backend(raw));
      const auto encoder_device = Text(nemo_speech_asr_result_salm_encoder_device(raw));
      const auto decoder_device = Text(nemo_speech_asr_result_salm_decoder_device(raw));
      if (!nemo_speech_asr_result_salm_encoder_gpu_verified(raw) ||
          !nemo_speech_asr_result_salm_decoder_gpu_verified(raw) ||
          !IsVulkan(encoder_backend) || !IsVulkan(decoder_backend) ||
          encoder_device.empty() || decoder_device.empty())
        return Fail(error, "native encoder and decoder Vulkan execution could not be verified");

      result->inference_provenance = ext::TranscriptionInferenceProvenance{
          .source = std::string(kSource),
          .audio_encoder = {.backend = "vulkan", .device_type = "gpu", .device_name = encoder_device,
                            .execution_verified = true, .cpu_fallback = false},
          .text_decoder = {.backend = "vulkan", .device_type = "gpu", .device_name = decoder_device,
                           .execution_verified = true, .cpu_fallback = false}};
      result->text = Text(nemo_speech_asr_result_transcript(raw, 0));
      result->decoded = Text(nemo_speech_asr_result_salm_text(raw));
      result->language = Text(nemo_speech_asr_result_language_code(raw, 0, 0));
      if (result->language.empty())
        result->language = request.language.value_or("und");
      result->audio_tokens = static_cast<std::size_t>(std::max(0, nemo_speech_asr_result_salm_audio_tokens(raw)));
      result->prompt_tokens = static_cast<std::size_t>(std::max(0, nemo_speech_asr_result_salm_prompt_tokens(raw)));
      result->generated_token_count =
          static_cast<std::size_t>(std::max(0, nemo_speech_asr_result_salm_completion_tokens(raw)));
      result->chunks = 1;
      result->incomplete = !nemo_speech_asr_result_salm_generation_complete(raw);
      result->unaligned_words = static_cast<std::size_t>(std::max(0, nemo_speech_asr_result_salm_unaligned_words(raw)));
      const auto alignment = Text(nemo_speech_asr_result_salm_alignment_status(raw));
      if (!alignment.empty())
        result->alignment_status = result->unaligned_words ? "partial" : alignment;
      const auto failure = Text(nemo_speech_asr_result_salm_failure_reason(raw));
      if (!failure.empty())
        result->timestamp_failure_reason = failure;
      if (result->unaligned_words || (!result->text.empty() && alignment != "aligned"))
        result->incomplete = true;
      const double duration = static_cast<double>(samples.size()) / 16000;
      const auto valid_time = [duration](double start, double end) {
        // The native activity API rounds seconds to milliseconds. Accept only
        // that final rounding interval, then clamp to the exact audio duration.
        return std::isfinite(start) && std::isfinite(end) && start >= 0 && start <= duration &&
               end >= start && end <= duration + 0.001;
      };
      for (std::size_t i = 0; i < nemo_speech_asr_result_salm_segment_count(raw); ++i) {
        nemo_speech_asr_salm_segment segment{};
        segment.size = sizeof(segment);
        if (!nemo_speech_asr_result_salm_segment_at(raw, i, &segment) ||
            !valid_time(segment.start, segment.end))
          return Fail(error, "native SDK returned invalid speaker activity bounds");
        result->segments.push_back({segment.start, std::min(segment.end, duration), {},
                                    segment.speaker_slot < 0 ? std::nullopt
                                      : std::optional("slot:" + std::to_string(segment.speaker_slot))});
      }
      for (std::size_t i = 0; i < nemo_speech_asr_result_salm_word_count(raw); ++i) {
        nemo_speech_asr_salm_word word{};
        word.size = sizeof(word);
        if (!nemo_speech_asr_result_salm_word_at(raw, i, &word) || !valid_time(word.start, word.end))
          return Fail(error, "native SDK returned invalid aligned word bounds");
        result->words.push_back({word.start, std::min(word.end, duration), Text(word.text),
                                 word.speaker_slot < 0 ? std::nullopt
                                   : std::optional("slot:" + std::to_string(word.speaker_slot))});
      }
      if (callhome_ && !PostprocessActivity(raw, duration, result, error))
        return false;
      if (CallState::Cancel(&state))
        return Fail(error, "transcription cancelled");
      std::stable_sort(result->words.begin(), result->words.end(), [](const auto& a, const auto& b) {
        return a.start < b.start;
      });
      if (!result->segments.empty())
        result->segment_timestamp_source = ext::TranscriptionTimestampSource::kNative;
      if (!result->words.empty())
        result->word_timestamp_source = ext::TranscriptionTimestampSource::kForcedAlignment;
      return true;
    } catch (const std::exception& failure) {
      return Fail(error, failure.what());
    }
  }

private:
  static bool PostprocessActivity(const nemo_speech_asr_result* raw, double duration,
                                  ext::TranscriptionResult* result, std::string* error) {
    const auto frames = nemo_speech_asr_result_salm_activity_frames(raw);
    const auto speakers = nemo_speech_asr_result_salm_activity_speakers(raw);
    const auto period = nemo_speech_asr_result_salm_activity_frame_seconds(raw);
    if (frames == 0 && result->segments.empty()) {
      // An unavailable timestamp head must keep its full lexical evidence and
      // partial status. There is no activity to reconstruct or postprocess.
      if (!result->text.empty()) {
        result->incomplete = true;
        if (!result->timestamp_failure_reason)
          result->timestamp_failure_reason = "native speaker activity probabilities unavailable";
      }
      return true;
    }
    if (frames <= 0 || speakers < 1 || speakers > 8 || !std::isfinite(period) ||
        std::abs(period - 0.01) > 1e-8 ||
        std::abs(static_cast<double>(frames) * period - duration) > 0.02)
      return Fail(error, "native SDK returned invalid speaker activity probability geometry");
    // At most one hour of 10 ms / eight-slot evidence; validate before any
    // multiplication/allocation, including malformed SDK results.
    const auto max_frames = static_cast<std::int64_t>(std::ceil(duration / 0.01)) + 2;
    if (frames > max_frames)
      return Fail(error, "native speaker activity probability buffer exceeds input duration");
    const auto values = static_cast<std::size_t>(frames) * static_cast<std::size_t>(speakers);
    std::vector<float> probabilities(values);
    if (nemo_speech_asr_result_salm_activity_probs(raw, probabilities.data(), values) != NEMO_SPEECH_ASR_OK)
      return Fail(error, "NeMo Speech SDK activity probabilities: " + Text(nemo_speech_asr_last_error()));
    if (!std::all_of(probabilities.begin(), probabilities.end(), [](float value) {
          return std::isfinite(value) && value >= 0 && value <= 1;
        }))
      return Fail(error, "native speaker activity probabilities must be finite values in [0,1]");
    std::size_t count = 0;
    if (nemo_speech_diar_postprocess_f32(probabilities.data(), values, frames, speakers, period,
                                       nullptr, nullptr, 0, &count) != NEMO_SPEECH_ASR_OK)
      return Fail(error, "NeMo Speech SDK speaker postprocessing: " + Text(nemo_speech_asr_last_error()));
    if (count > values)
      return Fail(error, "native speaker postprocessor returned an invalid segment count");
    std::vector<nemo_speech_diar_segment> native(count);
    const auto capacity = count;
    if (nemo_speech_diar_postprocess_f32(probabilities.data(), values, frames, speakers, period,
                                       nullptr, native.data(), capacity, &count) != NEMO_SPEECH_ASR_OK ||
        count > capacity)
      return Fail(error, "NeMo Speech SDK speaker postprocessing: " + Text(nemo_speech_asr_last_error()));
    std::vector<ext::TranscriptionSegment> segments;
    segments.reserve(count);
    for (std::size_t i = 0; i < count; ++i) {
      const auto& segment = native[i];
      // The pinned CallHome policy adds 79 ms at the end; the encoder can
      // include one final 10 ms frame. Clamp that native padding to the input.
      if (!std::isfinite(segment.start_time) || !std::isfinite(segment.end_time) ||
          segment.start_time < 0 || segment.end_time < segment.start_time ||
          segment.end_time > duration + 0.1 || segment.speaker < 1 || segment.speaker > speakers)
        return Fail(error, "native speaker postprocessor returned invalid bounds or slots");
      const auto start = std::min(segment.start_time, duration);
      const auto end = std::min(segment.end_time, duration);
      if (start < end)
        segments.push_back({start, end, {}, "slot:" + std::to_string(segment.speaker - 1)});
    }
    result->segments = std::move(segments);
    return true;
  }
  std::unique_ptr<nemo_speech_asr_recognizer, DestroyRecognizer> recognizer_;
  bool callhome_;
};
}  // namespace

bool Probe(std::string_view model_root) {
  auto reader = core::GgufReader::OpenFile(DecoderPath(model_root));
  return reader && reader->GetMetadataString("general.architecture") == "nemotron_h_moe" &&
         reader->GetMetadataString("nemo_speech.speech_model").value_or("").find("Transcribe") != std::string_view::npos;
}

bool Resolve(std::string_view model_root, std::string* error) {
  const auto decoder = DecoderPath(model_root);
  auto reader = core::GgufReader::OpenFile(decoder, error);
  if (!reader)
    return false;
  const auto named = reader->GetMetadataString("nemo_speech.speech_model");
  if (!named || !Probe(model_root))
    return Fail(error, "expected a NeMo Speech Nemotron Transcribe decoder GGUF");
  const std::filesystem::path filename(*named);
  if (filename.has_parent_path() || filename.is_absolute())
    return Fail(error, "decoder encoder filename must be a basename");
  std::error_code ec;
  if (!std::filesystem::is_regular_file(decoder.parent_path() / filename, ec))
    return Fail(error, "missing matching native Nemotron Transcribe encoder GGUF");
  return true;
}

std::unique_ptr<ext::AsrRunner> CreateRunner(const ext::AsrRunnerOptions& options,
                                           std::string* error) {
  bool callhome = true;
  if (const auto found = options.provider_options.find(kSpeakerSegmentsOption);
      found != options.provider_options.end()) {
    const auto* value = std::get_if<std::string>(&found->second);
    if (value == nullptr || (*value != "native" && *value != "callhome")) {
      Fail(error, "--nemotron-speaker-segments must be native or callhome");
      return {};
    }
    callhome = *value == "callhome";
  }
  // Default factories return structs by value, so the input `size` convention
  // alone cannot make different compiled SDK layouts binary compatible.
  if (nemo_speech_asr_sdk_abi_version() != NEMO_SPEECH_ASR_SDK_ABI_VERSION) {
    Fail(error, "Nemotron Transcribe requires matching NeMo Speech SDK ABI 3 headers/library");
    return {};
  }
  if (options.maximum_context_tokens < 256 || options.maximum_context_tokens > 262144) {
    Fail(error, "Nemotron Transcribe context must be in [256, 262144]");
    return {};
  }
  const auto model_path = DecoderPath(options.model_root).string();
  nemo_speech_asr_backend_config backend{};
  backend.size = sizeof(backend);
  backend.gpu = 0;
  nemo_speech_asr_model_config model{};
  model.size = sizeof(model);
  model.path = model_path.c_str();
  auto salm = nemo_speech_asr_salm_config_default();
  salm.encoder_path = options.projector_path.empty() ? nullptr : options.projector_path.c_str();
  salm.max_sequences = 1;
  salm.mtp_draft = 0;
  salm.batched = 0;
  salm.n_cpu_moe = 0;
  salm.n_ctx_per_sequence = static_cast<std::int32_t>(options.maximum_context_tokens);
  salm.max_context = salm.n_ctx_per_sequence;
  salm.n_batch = 1024;
  salm.encoder_max_batch = 4;
  salm.require_gpu_compute = true;
  nemo_speech_asr_recognizer_config config{};
  config.size = sizeof(config);
  config.backend = &backend;
  config.model = &model;
  config.salm = &salm;
  nemo_speech_asr_recognizer* handle = nullptr;
  if (nemo_speech_asr_create(&config, &handle) != NEMO_SPEECH_ASR_OK) {
    Fail(error, "NeMo Speech SDK: " + Text(nemo_speech_asr_last_error()));
    return {};
  }
  return std::make_unique<Runner>(handle, callhome);
}
}  // namespace gufo::models::nemotron_transcribe
