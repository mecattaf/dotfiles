#include "audio_encoder.hpp"

#include <array>

#include "audio_ops.hpp"
#include "blas.hpp"
#include "text_ops.hpp"

namespace gufo::models::vibevoice::hip {
namespace {
constexpr std::array<std::size_t, 6> kRatios{2, 2, 4, 5, 5, 8};
constexpr std::array<std::size_t, 7> kDepths{3, 3, 3, 3, 3, 3, 8};
constexpr std::size_t kChunk = 1440000, kTile = 4096;
struct Cache {
  Buffer<float> current, next;
};
}  // namespace
struct AudioEncoder::Impl {
  explicit Impl(std::shared_ptr<DeviceWeights> w, AudioEncoderOptions o)
      : weights(std::move(w)), options(o) {}
  ~Impl() = default;

  void Stop() {
    if (cancelled && cancelled())
      throw std::runtime_error("VibeVoice audio encoding cancelled");
  }
  void Fence() {
    Check(hipStreamSynchronize(stream), "VibeVoice audio execution");
    Check(hipGetLastError(), "VibeVoice audio kernel");
    Stop();
  }
  Cache& State(const std::string& name, std::size_t left,
               std::size_t channels) {
    auto [it, new_state] = states.try_emplace(name);
    if (new_state) {
      it->second.current.Reset(left * channels);
      it->second.next.Reset(left * channels);
      if (left)
        Check(hipMemsetAsync(it->second.current.get(), 0,
                             left * channels * sizeof(float), stream),
              "clear causal state");
    }
    return it->second;
  }
  void Commit(Cache& cache, const float* input, std::size_t rows, std::size_t c,
              std::size_t left) {
    AudioCacheUpdate(input, cache.current.get(), cache.next.get(), rows, c,
                     left, stream);
    std::swap(cache.current, cache.next);
  }
  void Gemm(const void* w, const void* x, float* y, std::size_t rows,
            std::size_t out, std::size_t in) {
    if (!lt.Run(w, x, y, rows, out, in, stream))
      LaunchGemmBf16(blas, w, x, y, rows, out, in, stream);
  }
  Buffer<float> Conv(const std::string& name, const float* input,
                     std::size_t rows, std::size_t in, std::size_t out,
                     std::size_t kernel, std::size_t stride) {
    Stop();
    if (rows % stride)
      throw std::invalid_argument("unaligned VibeVoice causal chunk");
    auto& cache = State(name, kernel - stride, in);
    const auto* w = weights->Bf16(name + ".conv.weight", {out, in, kernel});
    const auto* b = weights->Float(name + ".conv.bias", out);
    const auto count = rows / stride;
    Buffer<float> output(count * out);
    Buffer<hip_bfloat16> columns(std::min(count, kTile) * in * kernel);
    for (std::size_t first = 0; first < count; first += kTile) {
      const auto n = std::min(kTile, count - first);
      AudioIm2Col(input, cache.current.get(), columns.get(), rows, in, kernel,
                  stride, first, n, stream);
      Gemm(w, columns.get(), output.get() + first * out, n, out, in * kernel);
      AudioBias(output.get() + first * out, b, n, out, stream, true);
      Stop();
    }
    Commit(cache, input, rows, in, kernel - stride);
    return output;
  }
  void Block(const std::string& name, float* hidden, std::size_t rows,
             std::size_t width) {
    Stop();
    Buffer<hip_bfloat16> normalized_bf(rows * width);
    Buffer<float> normalized(rows * width), mixed(rows * width);
    LaunchTextRMSNorm(hidden, weights->Float(name + ".norm.weight", width),
                      normalized_bf.get(), rows, width, 1e-5F, stream);
    LaunchTextBfloat16ToFloat(normalized_bf.get(), normalized.get(),
                              rows * width, stream);
    auto& cache = State(name + ".mixer", 6, width);
    AudioDepthwise(normalized.get(), cache.current.get(),
                   weights->Bf16(name + ".mixer.conv.weight", {width, 1, 7}),
                   weights->Float(name + ".mixer.conv.bias", width),
                   mixed.get(), rows, width, 7, stream);
    Commit(cache, normalized.get(), rows, width, 6);
    AudioScaledResidual(hidden, mixed.get(), nullptr,
                        weights->Float(name + ".gamma", width), rows, width,
                        stream);
    const auto* norm = weights->Float(name + ".ffn_norm.weight", width);
    const auto* up =
        weights->Bf16(name + ".ffn.linear1.weight", {width * 4, width});
    const auto* down =
        weights->Bf16(name + ".ffn.linear2.weight", {width, width * 4});
    const auto* ub = weights->Float(name + ".ffn.linear1.bias", width * 4);
    const auto* db = weights->Float(name + ".ffn.linear2.bias", width);
    const auto* gamma = weights->Float(name + ".ffn_gamma", width);
    const auto tile = std::min(rows, kTile);
    Buffer<hip_bfloat16> ffn_in(tile * width), activated(tile * width * 4);
    Buffer<float> up_values(tile * width * 4), down_values(tile * width);
    for (std::size_t first = 0; first < rows; first += kTile) {
      const auto n = std::min(kTile, rows - first);
      LaunchTextRMSNorm(hidden + first * width, norm, ffn_in.get(), n, width,
                        1e-5F, stream);
      Gemm(up, ffn_in.get(), up_values.get(), n, width * 4, width);
      // Official RMSNorm preserves channel-first backing under [B,T,C].
      // Its non-contiguous Linear uses BF16 matmul then BF16 bias addition;
      // a singleton whole-chunk T is contiguous and uses fused addmm instead.
      // Use whole rows here, not the current4096-row execution tile length.
      AudioGelu(up_values.get(), ub, activated.get(), n, width * 4, stream,
                rows > 1);
      Gemm(down, activated.get(), down_values.get(), n, width, width * 4);
      AudioScaledResidual(hidden + first * width, down_values.get(), db, gamma,
                          n, width, stream);
      Stop();
    }
    Fence();
  }
  Buffer<float> Tower(std::string prefix, const float* input, std::size_t rows,
                      std::size_t latent) {
    auto hidden = Conv(prefix + ".stem.conv", input, rows, 1, 32, 7, 1);
    for (std::size_t block = 0; block < kDepths[0]; ++block)
      Block(prefix + ".stem.stage." + std::to_string(block), hidden.get(), rows,
            32);
    std::size_t width = 32;
    for (std::size_t stage = 0; stage < kRatios.size(); ++stage) {
      const auto name = prefix + ".conv_layers." + std::to_string(stage);
      hidden = Conv(name + ".conv", hidden.get(), rows, width, width * 2,
                    kRatios[stage] * 2, kRatios[stage]);
      rows /= kRatios[stage];
      width *= 2;
      for (std::size_t block = 0; block < kDepths[stage + 1]; ++block)
        Block(name + ".stage." + std::to_string(block), hidden.get(), rows,
              width);
    }
    return Conv(prefix + ".head", hidden.get(), rows, width, latent, 7, 1);
  }
  Buffer<float> Project(const char* type, const float* latents,
                        std::size_t rows, std::size_t latent) {
    const std::string name = std::string("multi_modal_projector.") + type;
    Buffer<hip_bfloat16> in(rows * latent), normalized(rows * kHidden);
    Buffer<float> hidden(rows * kHidden), out(rows * kHidden);
    LaunchTextRoundBfloat16(const_cast<float*>(latents), rows * latent, stream);
    // The encoder stores float values exactly representable as BF16.
    FloatToBfloat16(latents, in.get(), rows * latent, stream);
    Gemm(weights->Bf16(name + "_linear_1.weight", {kHidden, latent}), in.get(),
         hidden.get(), rows, kHidden, latent);
    AudioBias(hidden.get(), weights->Float(name + "_linear_1.bias", kHidden),
              rows, kHidden, stream,
              options.round_connector_input_before_bias && rows > 1);
    LaunchTextRMSNorm(hidden.get(),
                      weights->Float(name + "_norm.weight", kHidden),
                      normalized.get(), rows, kHidden, 1e-6F, stream);
    Gemm(weights->Bf16(name + "_linear_2.weight", {kHidden, kHidden}),
         normalized.get(), out.get(), rows, kHidden, kHidden);
    AudioBias(out.get(), weights->Float(name + "_linear_2.bias", kHidden), rows,
              kHidden, stream);
    return out;
  }
  const float* Encode(std::span<const float> audio,
                      const AudioNoiseOptions& noise,
                      const std::function<bool()>& stop, AudioTrace* trace) {
    if (audio.empty() || audio.size() % kHop)
      throw std::invalid_argument("VibeVoice encoder input is not hop padded");
    states.clear();
    cancelled = stop;
    tokens = audio.size() / kHop;
    projected.Reset(tokens * kHidden);
    if (trace)
      *trace = {};
    Buffer<float> captured;
    if (!noise.captured_additive_noise.empty()) {
      if (noise.captured_additive_noise.size() != tokens * 64)
        throw std::invalid_argument("captured acoustic noise shape mismatch");
      captured.Reset(tokens * 64);
      Check(hipMemcpyAsync(captured.get(), noise.captured_additive_noise.data(),
                           tokens * 64 * sizeof(float), hipMemcpyHostToDevice,
                           stream),
            "upload captured noise");
    }
    for (std::size_t first = 0; first < audio.size(); first += kChunk) {
      Stop();
      const auto samples = std::min(kChunk, audio.size() - first),
                 rows = samples / kHop;
      Buffer<float> input(samples);
      Check(hipMemcpyAsync(input.get(), audio.data() + first,
                           samples * sizeof(float), hipMemcpyHostToDevice,
                           stream),
            "upload waveform");
      LaunchTextRoundBfloat16(input.get(), samples, stream);
      auto acoustic =
          Tower("acoustic_tokenizer_encoder", input.get(), samples, 64);
      auto semantic =
          Tower("semantic_tokenizer_encoder", input.get(), samples, 128);
      if (noise.sample || captured.get())
        AudioNoise(acoustic.get(), captured.get(), rows * 64, noise.seed,
                   (first / kHop) * 64, stream, noise.rng_offset);
      if (trace) {
        const auto a = trace->acoustic.size(), s = trace->semantic.size();
        trace->acoustic.resize(a + rows * 64);
        trace->semantic.resize(s + rows * 128);
        Check(hipMemcpyAsync(trace->acoustic.data() + a, acoustic.get(),
                             rows * 64 * sizeof(float), hipMemcpyDeviceToHost,
                             stream),
              "trace acoustic");
        Check(hipMemcpyAsync(trace->semantic.data() + s, semantic.get(),
                             rows * 128 * sizeof(float), hipMemcpyDeviceToHost,
                             stream),
              "trace semantic");
        Fence();
      }
      auto a = Project("acoustic", acoustic.get(), rows, 64),
           s = Project("semantic", semantic.get(), rows, 128);
      AudioSum(a.get(), s.get(), projected.get() + (first / kHop) * kHidden,
               rows * kHidden, stream);
      Fence();
    }
    if (trace) {
      trace->projected.resize(tokens * kHidden);
      Check(hipMemcpyAsync(trace->projected.data(), projected.get(),
                           tokens * kHidden * sizeof(float),
                           hipMemcpyDeviceToHost, stream),
            "trace projected");
      Fence();
    }
    states.clear();
    cancelled = {};
    return projected.get();
  }
  std::shared_ptr<DeviceWeights> weights;
  AudioEncoderOptions options;
  Stream stream;
  Blas blas{stream};
  GemmLt lt;
  std::map<std::string, Cache, std::less<>> states;
  Buffer<float> projected;
  std::size_t tokens{};
  std::function<bool()> cancelled;
};
AudioEncoder::AudioEncoder(std::shared_ptr<DeviceWeights> w,
                           AudioEncoderOptions options)
    : impl_(std::make_unique<Impl>(std::move(w), options)) {}
AudioEncoder::~AudioEncoder() = default;
const float* AudioEncoder::Encode(std::span<const float> audio,
                                  const AudioNoiseOptions& noise,
                                  const std::function<bool()>& cancelled,
                                  AudioTrace* trace) {
  return impl_->Encode(audio, noise, cancelled, trace);
}
std::size_t AudioEncoder::tokens() const {
  return impl_->tokens;
}
}  // namespace gufo::models::vibevoice::hip
