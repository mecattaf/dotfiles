#include <chrono>
#include <gufo/ext/audio.hpp>
#include <mutex>
#include <stdexcept>

#include "dflash_model.hpp"
#include "hip/audio_encoder.hpp"
#include "hip/dflash.hpp"
#include "hip/text_decoder.hpp"
#include "model_files.hpp"
#include "runner.hpp"
#include "tokenizer.hpp"
#include "transcript.hpp"

namespace gufo::models::vibevoice {
namespace {
using Clock = std::chrono::steady_clock;
double Millis(Clock::time_point start) {
  return std::chrono::duration<double, std::milli>(Clock::now() - start)
      .count();
}
AttentionMode Attention(const ext::AsrRunnerOptions& options) {
  if (const auto* mode = ext::FindOption<std::string>(
          options.provider_options, "--vibevoice-attention-mode"))
    return ParseAttentionMode(*mode);
  return AttentionMode::kAotriton;
}
class Runner final : public ext::AsrRunner {
public:
  explicit Runner(const ext::AsrRunnerOptions& options)
      : files_(std::make_shared<ModelFiles>(options.model_root)),
        tokenizer_(options.model_root),
        weights_(std::make_shared<hip::DeviceWeights>(files_)),
        encoder_(weights_),
        attention_mode_(Attention(options)),
        decoder_(weights_, options.maximum_context_tokens, attention_mode_),
        context_capacity_(options.maximum_context_tokens) {
    if (const auto* seed = ext::FindOption<std::int64_t>(
            options.provider_options, "--vibevoice-noise-seed")) {
      if (*seed < 0)
        throw std::invalid_argument("VibeVoice noise seed must be nonnegative");
      noise_seed_ = static_cast<std::uint64_t>(*seed);
    }
    if (const auto* mode = ext::FindOption<std::string>(
            options.provider_options, "--vibevoice-noise-mode"))
      noise_mode_ = ParseNoiseMode(*mode);
    if (const auto* path = ext::FindOption<std::string>(
            options.provider_options, "--vibevoice-draft");
        path && !path->empty() && *path != "off") {
      if (attention_mode_ != AttentionMode::kAotriton)
        throw std::invalid_argument(
            "VibeVoice DFlash2 requires qualified aotriton target attention");
      auto draft_files = dflash::LoadFiles(*path);
      auto draft_weights = std::make_shared<hip::DeviceWeights>(draft_files);
      draft_ = std::make_unique<hip::DFlash>(weights_, draft_weights,
                                             context_capacity_);
    }
    int device;
    hip::Check(hipGetDevice(&device), "VibeVoice current HIP device");
    hipDeviceProp_t prop{};
    hip::Check(hipGetDeviceProperties(&prop, device),
               "VibeVoice HIP device properties");
    device_ = prop.name;
  }
  std::string ModelId() const override { return "vibevoice-asr"; }
  std::string BackendName() const override { return "vibevoice-native-hip"; }
  std::size_t MaximumNewTokens() const override { return 65536; }
  std::uint64_t MaximumAudioSeconds() const override { return 3600; }
  std::uint32_t InputSampleRate() const override { return kRate; }
  bool Transcribe(const ext::TranscriptionRequest& request,
                  const ext::CancellationCheck& stopped,
                  ext::TranscriptionResult* result,
                  std::string* error) override {
    if (!result) {
      if (error)
        *error = "null VibeVoice transcription result";
      return false;
    }
    *result = {};
    const auto started = Clock::now();
    std::unique_lock lock(mutex_);
    result->timings.queue_ms = Millis(started);
    try {
      if (quarantined_)
        throw std::runtime_error(
            "VibeVoice HIP runner quarantined after "
            "execution failure; unload/reload required");
      if (stopped && stopped())
        throw std::runtime_error("VibeVoice transcription cancelled");
      if (request.wav.empty() == request.pcm16k.empty())
        throw std::invalid_argument("VibeVoice needs exactly one audio source");
      if (request.max_new_tokens == 0 || request.max_new_tokens > 65536)
        throw std::invalid_argument("VibeVoice token budget must be1..65536");
      const auto decode = Clock::now();
      std::vector<float> audio;
      if (!request.wav.empty()) {
        const core::AudioLimits limits{.max_channels = 8,
                                       .min_sample_rate = 8000,
                                       .max_sample_rate = 192000,
                                       .max_seconds = 3600,
                                       .max_pcm_bits = 32,
                                       .downmix_mono = true};
        const auto decoded = core::DecodeAudio(request.wav, limits, stopped);
        audio = core::Resample(decoded.samples, decoded.sample_rate, kRate);
      } else
        audio = core::Resample(request.pcm16k, 16000, kRate);
      result->sample_rate = kRate;
      result->audio_samples = audio.size();
      result->timings.decode_audio_ms = Millis(decode);
      const auto feature = Clock::now();
      std::vector<float> normalized;
      try {
        normalized = NormalizeWaveform(audio);
      } catch (const std::invalid_argument&) {
        result->invalid_audio = true;
        throw;
      }
      result->timings.feature_extraction_ms = Millis(feature);
      std::string context = request.context;
      if (request.language && !request.language->empty()) {
        if (request.language->size() > 64 ||
            request.language->find_first_of("\r\n\0", 0, 3) !=
                std::string::npos)
          throw std::invalid_argument("invalid VibeVoice language hint");
        if (!context.empty())
          context += '\n';
        context += "Spoken language hint: " + *request.language;
      }
      const auto prompt =
          tokenizer_.Prompt(normalized.size() / kHop,
                            static_cast<double>(audio.size()) / kRate, context);
      if (prompt.size() > context_capacity_ ||
          request.max_new_tokens > context_capacity_ - prompt.size())
        throw std::invalid_argument(
            "VibeVoice prompt plus output budget exceeds configured context");
      const auto encode = Clock::now();
      const float* embeddings;
      try {
        embeddings =
            encoder_.Encode(normalized,
                            {.seed = noise_seed_,
                             .sample = noise_mode_ == NoiseMode::kSample,
                             .captured_additive_noise = {}},
                            stopped);
      } catch (...) {
        if (!(stopped && stopped()))
          quarantined_ = true;
        throw;
      }
      result->timings.audio_encoder_ms = Millis(encode);
      std::string published;
      const auto callback = [&](std::span<const std::uint32_t> ids) {
        if (stopped && stopped())
          return false;
        if (!request.on_text)
          return true;
        const auto text = CompletePrefixText(tokenizer_.Decode(ids, true));
        if (!text.starts_with(published))
          throw std::runtime_error("VibeVoice complete JSON prefix revised");
        if (text.size() == published.size())
          return true;
        published = text;
        return request.on_text(text);
      };
      const auto generate = Clock::now();
      try {
        result->generated_ids = decoder_.Generate(
            prompt, embeddings, encoder_.tokens(), request.max_new_tokens,
            stopped, callback, nullptr, draft_.get());
      } catch (...) {
        if (!(stopped && stopped()))
          quarantined_ = true;
        throw;
      }
      result->timings.text_decoder_ms = Millis(generate);
      result->generated_token_count = result->generated_ids.size();
      result->decoded = tokenizer_.Decode(result->generated_ids, false);
      const auto plain = tokenizer_.Decode(result->generated_ids, true);
      const bool complete = !result->generated_ids.empty() &&
                            result->generated_ids.back() == kEosToken;
      result->incomplete = !complete;
      try {
        ParseTranscript(plain, static_cast<double>(audio.size()) / kRate,
                        result);
        result->alignment_status = complete ? "complete" : "partial";
      } catch (const std::exception& failure) {
        // Preserve the actual failed model output, with no repaired JSON or
        // invented speaker/time rows. The caller retains it as a candidate.
        result->text = plain;
        result->incomplete = true;
        result->alignment_status = "unavailable";
        result->timestamp_failure_reason =
            std::string("native structured output: ") + failure.what();
      }
      if (!complete && !result->timestamp_failure_reason)
        result->timestamp_failure_reason =
            "native decoder did not reach end-of-turn within output budget";
      if (request.on_text && (!result->text.starts_with(published) ||
                              !request.on_text(result->text)))
        throw std::runtime_error(
            "VibeVoice output cancelled or final text revised");
      // Every neural path above is a native HIP kernel or HIP BLAS operation;
      // both encoders and decoder must have completed successful stream fences.
      const ext::TranscriptionDeviceProof proof{.backend = "hip",
                                                .device_type = "gpu",
                                                .device_name = device_,
                                                .execution_verified = true,
                                                .cpu_fallback = false};
      result->inference_provenance = ext::TranscriptionInferenceProvenance{
          .source =
              "call-diarization:vibevoice-native-hip:bf16-causal-gqa-v1:" +
              (noise_mode_ == NoiseMode::kSample
                   ? "sample:seed=" + std::to_string(noise_seed_)
                   : std::string("mean")) +
              ":attention=" + std::string(AttentionModeName(attention_mode_)) +
              (draft_ ? ":draft=dflash2-bf16-v1:verify=canonical-m1" : ""),
          .audio_encoder = proof,
          .text_decoder = proof};
      result->chunks = 1;
      result->timings.total_ms = Millis(started);
      return true;
    } catch (const core::AudioError& e) {
      result->invalid_audio = true;
      if (error)
        *error = e.what();
    } catch (const std::invalid_argument& e) {
      if (error)
        *error = e.what();
    } catch (const std::exception& e) {
      if (error)
        *error = e.what();
    }
    result->timings.total_ms = Millis(started);
    return false;
  }

private:
  std::shared_ptr<ModelFiles> files_;
  Tokenizer tokenizer_;
  std::shared_ptr<hip::DeviceWeights> weights_;
  hip::AudioEncoder encoder_;
  AttentionMode attention_mode_;
  hip::TextDecoder decoder_;
  std::size_t context_capacity_;
  std::unique_ptr<hip::DFlash> draft_;
  std::uint64_t noise_seed_{};
  NoiseMode noise_mode_{NoiseMode::kSample};
  std::string device_;
  std::mutex mutex_;
  bool quarantined_{};
};
}  // namespace
std::unique_ptr<ext::AsrRunner> CreateRunner(
    const ext::AsrRunnerOptions& options, std::string* error) {
  try {
    return std::make_unique<Runner>(options);
  } catch (const std::exception& e) {
    if (error)
      *error = e.what();
    return {};
  }
}
bool Resolve(std::string_view directory, std::string* error) {
  try {
    ModelFiles files{std::filesystem::path(directory)};
    return true;
  } catch (const std::exception& e) {
    if (error)
      *error = e.what();
    return false;
  }
}
}  // namespace gufo::models::vibevoice
