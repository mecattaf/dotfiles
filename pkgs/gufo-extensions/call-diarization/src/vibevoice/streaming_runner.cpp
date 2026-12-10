#include "streaming_runner.hpp"

#include <chrono>
#include <cmath>
#include <gufo/ext/audio.hpp>
#include <mutex>

#include "hip/audio_encoder.hpp"
#include "hip/text_decoder.hpp"
#include "streaming_session.hpp"
#include "tokenizer.hpp"

namespace gufo::models::vibevoice_streaming {
namespace {
namespace vv = gufo::models::vibevoice;
using Clock = std::chrono::steady_clock;
double Millis(Clock::time_point started) {
  return std::chrono::duration<double, std::milli>(Clock::now() - started).count();
}
void Metadata(const std::filesystem::path& directory) {
  vv::ValidateStreamingConfig(vv::ReadJson(directory / "config.json"));
  vv::ValidateStreamingProcessor(vv::ReadJson(directory / "preprocessor_config.json"));
}
vv::Tokenizer CheckedTokenizer(const std::filesystem::path& directory) {
  vv::Tokenizer tokenizer(directory);
  if (tokenizer.Encode("<|text_chunk_end|>") != std::vector<std::uint32_t>{vv::kStreamingChunkEnd} ||
      tokenizer.Encode("<|endoftext|>") != std::vector<std::uint32_t>{vv::kStreamingEos})
    throw std::invalid_argument("streaming VibeVoice requires its original chunk-end/EOS tokenizer");
  return tokenizer;
}
std::string Visible(const vv::Tokenizer& tokenizer, std::span<const std::uint32_t> ids) {
  auto text = tokenizer.Decode(ids, true);
  // Match upstream's final literal-marker removal after skip_special_tokens.
  for (std::string_view marker : {"<|text_chunk_end|>", "<|object_ref_start|>", "<|object_ref_end|>",
                                  "<|box_start|>", "<|speech_start|>", "<|speech_end|>", "<|speech_pad|>"})
    for (auto at = text.find(marker); at != std::string::npos; at = text.find(marker, at))
      text.erase(at, marker.size());
  return text;
}
struct Shared {
  Shared(const std::filesystem::path& directory, std::size_t capacity, std::uint64_t initial_seed,
         vv::AttentionMode attention)
      : files(std::make_shared<vv::ModelFiles>(directory,
              [directory](const json::Value& config) {
                vv::ValidateStreamingConfig(config);
                vv::ValidateStreamingProcessor(vv::ReadJson(directory / "preprocessor_config.json"));
              }, &vv::StreamingTensorName)),
        tokenizer(CheckedTokenizer(directory)), weights(std::make_shared<vv::hip::DeviceWeights>(files)),
        encoder(weights, {.round_connector_input_before_bias = true}), decoder(weights, capacity, attention),
        seed(initial_seed), attention_mode(attention) {
    int current;
    vv::hip::Check(hipGetDevice(&current), "streaming VibeVoice current HIP device");
    hipDeviceProp_t properties{};
    vv::hip::Check(hipGetDeviceProperties(&properties, current), "streaming VibeVoice HIP device properties");
    device = properties.name;
  }
  std::shared_ptr<vv::ModelFiles> files;
  vv::Tokenizer tokenizer;
  std::shared_ptr<vv::hip::DeviceWeights> weights;
  vv::hip::AudioEncoder encoder;
  vv::hip::TextDecoder decoder;
  std::uint64_t seed;
  vv::AttentionMode attention_mode;
  std::string device;
  std::mutex mutex;
  bool quarantined{false};
};
class Backend final : public vv::StreamingBackend {
public:
  explicit Backend(std::shared_ptr<Shared> shared)
      : shared_(std::move(shared)), lock_(shared_->mutex, std::try_to_lock) {
    if (!lock_.owns_lock())
      throw std::runtime_error("streaming VibeVoice decoder already has an active session");
    if (shared_->quarantined)
      throw std::runtime_error("streaming VibeVoice runner quarantined; unload/reload required");
  }
  void Begin(std::string_view context, const ext::CancellationCheck& stopped) override {
    const auto started = Clock::now();
    const auto prompt = shared_->tokenizer.Encode(vv::StreamingPrompt(context));
    prompt_tokens = prompt.size();
    try { shared_->decoder.Begin(prompt, stopped); }
    catch (...) { Quarantine(stopped); throw; }
    decoder_ms += Millis(started);
  }
  vv::StreamingChunkOutput Step(std::span<const float> window, std::uint64_t rng_offset,
                                 std::size_t maximum, const ext::CancellationCheck& stopped) override {
    try {
      const auto encode = Clock::now();
      const auto* features = shared_->encoder.Encode(window,
          {.seed = shared_->seed, .rng_offset = rng_offset, .sample = true, .captured_additive_noise = {}}, stopped);
      if (shared_->encoder.tokens() != vv::kStreamingFrames + vv::kStreamingLookaheadFrames)
        throw std::runtime_error("streaming VibeVoice encoder returned wrong window geometry");
      encoder_ms += Millis(encode);
      audio_tokens += shared_->encoder.tokens();
      const auto generate = Clock::now();
      shared_->decoder.AppendAudio(features, shared_->encoder.tokens(),
                                    vv::kStreamingSpeechStart, vv::kStreamingSpeechEnd, stopped);
      const auto output = shared_->decoder.DecodeChunk(maximum, vv::kStreamingChunkEnd, vv::kStreamingEos, stopped);
      decoder_ms += Millis(generate);
      auto selected_ids = output.ids;
      if (output.reached_chunk_end) selected_ids.push_back(vv::kStreamingChunkEnd);
      else if (output.reached_eos) selected_ids.push_back(vv::kStreamingEos);
      return {.text = Visible(shared_->tokenizer, output.ids),
              .raw_text = shared_->tokenizer.Decode(selected_ids, false),
              .ids = std::move(selected_ids), .incomplete = output.incomplete};
    } catch (...) {
      Quarantine(stopped);
      throw;
    }
  }
  std::size_t prompt_tokens{}, audio_tokens{};
  double encoder_ms{}, decoder_ms{};
private:
  void Quarantine(const ext::CancellationCheck& stopped) noexcept {
    try { if (stopped && stopped()) return; } catch (...) {}
    shared_->quarantined = true;
  }
  std::shared_ptr<Shared> shared_;
  // The actual decoder owns one KV cache. Hold its native ownership guard for
  // the session lifetime; an overlapping caller fails instead of sharing it.
  std::unique_lock<std::mutex> lock_;
};
class Runner final : public ext::AsrRunner {
public:
  explicit Runner(std::shared_ptr<Shared> shared) : shared_(std::move(shared)) {}
  std::string ModelId() const override { return "vibevoice-asr-streaming-7b"; }
  std::string BackendName() const override { return "vibevoice-streaming-native-hip"; }
  std::uint32_t InputSampleRate() const override { return vv::kRate; }
  std::size_t MaximumNewTokens() const override { return 65536; }
  std::uint64_t MaximumAudioSeconds() const override { return 3600; }
  bool SupportsLiveTranscription() const override { return true; }
  std::unique_ptr<ext::LiveTranscription> CreateLiveTranscription(std::uint32_t rate,
                                                               std::string* error) override {
    try { return std::make_unique<vv::StreamingSession>(std::make_unique<Backend>(shared_), rate); }
    catch (const std::exception& failure) { if (error) *error = failure.what(); return {}; }
  }
  bool Transcribe(const ext::TranscriptionRequest& request, const ext::CancellationCheck& stopped,
                  ext::TranscriptionResult* result, std::string* error) override {
    if (!result) { if (error) *error = "null streaming VibeVoice result"; return false; }
    *result = {};
    const auto started = Clock::now();
    struct FinishTiming {
      ext::TranscriptionResult& result; Clock::time_point started;
      ~FinishTiming() { result.timings.total_ms = Millis(started); }
    } finish{*result, started};
    try {
      if (request.wav.empty() == request.pcm16k.empty())
        throw std::invalid_argument("streaming VibeVoice needs exactly one audio source");
      if (!request.max_new_tokens || request.max_new_tokens > MaximumNewTokens())
        throw std::invalid_argument("streaming VibeVoice token budget must be1..65536");
      const auto decode = Clock::now();
      std::vector<float> samples;
      std::uint32_t rate = 16000;
      if (!request.wav.empty()) {
        core::AudioLimits limits;
        limits.formats = core::AudioFormats::kAll;
        limits.max_seconds = MaximumAudioSeconds();
        limits.downmix_mono = true;
        const auto audio = core::DecodeAudio(request.wav, limits, stopped);
        samples = audio.samples;
        rate = audio.sample_rate;
      } else samples.assign(request.pcm16k.begin(), request.pcm16k.end());
      if (samples.empty() || samples.size() > MaximumAudioSeconds() * rate ||
          !std::all_of(samples.begin(), samples.end(), [](float value) { return std::isfinite(value); })) {
        result->invalid_audio = true;
        throw std::invalid_argument("streaming VibeVoice audio must be finite, nonempty and at most one hour");
      }
      result->timings.decode_audio_ms = Millis(decode);
      auto context = request.context;
      if (request.language && !request.language->empty()) {
        if (request.language->size() > 64 || request.language->find_first_of("\r\n\0", 0, 3) != std::string::npos)
          throw std::invalid_argument("invalid streaming VibeVoice language hint");
        if (!context.empty()) context += '\n';
        context += "Spoken language hint: " + *request.language;
      }
      auto backend = std::make_unique<Backend>(shared_);
      const auto* stats = backend.get();
      vv::StreamingSession session(std::move(backend), rate, context, request.max_new_tokens, stopped);
      std::string cumulative, failure;
      const auto on_text = [&](std::string_view delta) {
        cumulative += delta;
        return !request.on_text || request.on_text(cumulative);
      };
      // Feed bounded packets through the same retained live path as the socket.
      for (std::size_t first = 0; first < samples.size(); first += 4096)
        if (!session.Push(std::span(samples).subspan(first, std::min<std::size_t>(4096, samples.size() - first)), on_text, &failure))
          throw std::runtime_error(failure);
      if (!session.Finish(on_text, &failure)) throw std::runtime_error(failure);
      result->text = session.text();
      result->decoded = session.raw_text();
      result->generated_ids = session.generated_ids();
      result->generated_token_count = result->generated_ids.size();
      result->sample_rate = vv::kRate;
      result->audio_samples = session.audio_samples();
      result->segments = session.segments();
      if (!result->segments.empty()) result->segment_timestamp_source = ext::TranscriptionTimestampSource::kChunkBounds;
      result->language = request.language.value_or("und");
      result->incomplete = session.incomplete();
      result->alignment_status = result->incomplete ? "partial" : "chunk_bounds";
      result->chunks = session.chunks().size();
      result->audio_tokens = stats->audio_tokens;
      result->prompt_tokens = stats->prompt_tokens + stats->audio_tokens + 2 * result->chunks;
      result->timings.audio_encoder_ms = stats->encoder_ms;
      result->timings.text_decoder_ms = stats->decoder_ms;
      const ext::TranscriptionDeviceProof proof{.backend="hip", .device_type="gpu", .device_name=shared_->device,
                                               .execution_verified=true, .cpu_fallback=false};
      result->inference_provenance = ext::TranscriptionInferenceProvenance{
          .source="call-diarization:vibevoice-streaming-native-hip:60d858:chunk26-v1:attention=" +
                      std::string(vv::AttentionModeName(shared_->attention_mode)),
          .audio_encoder=proof, .text_decoder=proof};
      return true;
    } catch (const core::AudioError& failure) {
      result->invalid_audio = failure.status() != core::AudioStatus::kStopped;
      if (error) *error = failure.what();
    } catch (const std::exception& failure) { if (error) *error = failure.what(); }
    return false;
  }
private:
  std::shared_ptr<Shared> shared_;
};
}  // namespace
bool Probe(std::string_view root) {
  try { Metadata(std::filesystem::path(root)); return true; } catch (...) { return false; }
}
bool Resolve(std::string_view root, std::string* error) {
  try {
    Metadata(std::filesystem::path(root));
    vv::ModelFiles files(std::filesystem::path(root), &vv::ValidateStreamingConfig, &vv::StreamingTensorName);
    (void)CheckedTokenizer(std::filesystem::path(root));
    return true;
  } catch (const std::exception& failure) { if (error) *error = failure.what(); return false; }
}
std::unique_ptr<ext::AsrRunner> CreateRunner(const ext::AsrRunnerOptions& options, std::string* error) {
  try {
    std::uint64_t seed = 42;
    if (const auto* configured = ext::FindOption<std::int64_t>(options.provider_options, "--vibevoice-noise-seed")) {
      if (*configured < 0) throw std::invalid_argument("streaming VibeVoice seed must be nonnegative");
      seed = static_cast<std::uint64_t>(*configured);
    }
    if (options.maximum_context_tokens < 2 || options.maximum_context_tokens > 131072)
      throw std::invalid_argument("streaming VibeVoice context must be2..131072");
    auto attention = vv::AttentionMode::kEager;
    if (const auto* configured = ext::FindOption<std::string>(options.provider_options, "--vibevoice-attention-mode"))
      attention = vv::ParseAttentionMode(*configured);
    return std::make_unique<Runner>(std::make_shared<Shared>(options.model_root, options.maximum_context_tokens, seed,
                                                          attention));
  } catch (const std::exception& failure) { if (error) *error = failure.what(); return {}; }
}
}  // namespace gufo::models::vibevoice_streaming
