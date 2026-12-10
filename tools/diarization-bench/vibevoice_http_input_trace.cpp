// CPU-only exact HTTP input diagnostic against pinned private host source.
// This is a benchmark tool, never a dependency of the native extension.
#include <bit>
#include <fstream>
#include <gufo/ext/audio.hpp>
#include <iostream>
#include <map>

#include "model_files.hpp"
#include "src/serving/audio/audio_buffer.hpp"

namespace v = gufo::models::vibevoice;
template<class T>
void Write(const std::filesystem::path& path, const std::vector<T>& data) {
  if (std::filesystem::exists(path))
    throw std::invalid_argument("trace file already exists");
  std::ofstream out(path, std::ios::binary);
  out.write(reinterpret_cast<const char*>(data.data()), data.size() * sizeof(T));
  if (!out)
    throw std::runtime_error("trace write failed");
}
int main(int argc, char** argv) {
  try {
    std::map<std::string, std::string> args;
    for (int i = 1; i < argc; i += 2)
      if (i + 1 == argc || !args.emplace(argv[i], argv[i + 1]).second)
        throw std::invalid_argument("expected unique --name value pairs");
    const auto output = std::filesystem::path(args.at("--out"));
    if (!std::filesystem::create_directory(output))
      throw std::runtime_error("trace output must be a new directory");
    std::ifstream in(args.at("--audio"), std::ios::binary | std::ios::ate);
    const auto size = in.tellg();
    if (!in || size <= 0 || static_cast<std::uint64_t>(size) > (512ULL << 20))
      throw std::invalid_argument("input audio must be1..512MiB");
    std::vector<std::byte> bytes(static_cast<std::size_t>(size));
    in.seekg(0);
    in.read(reinterpret_cast<char*>(bytes.data()), size);
    if (!in)
      throw std::runtime_error("short input audio read");
    const gufo::core::AudioLimits limits{.max_channels = 8,
        .min_sample_rate = 8000, .max_sample_rate = 192000,
        .max_seconds = 3600, .max_pcm_bits = 32, .downmix_mono = true};
    gufo::server::AudioBuffer uploaded;
    std::string error;
    if (!gufo::server::DecodeTranscriptionAudio(bytes, {}, &uploaded, &error, 3600))
      throw std::runtime_error("HTTP decode failed: " + error);
    const auto http_normalized = gufo::server::ResampleMono(uploaded, v::kRate);
    const auto provider_wav = gufo::server::EncodeMonoFloatWav(http_normalized, v::kRate);
    const auto decoded = gufo::core::DecodeAudio(provider_wav, limits, {});
    const auto resampled = gufo::core::Resample(decoded.samples, decoded.sample_rate, v::kRate);
    if (resampled != http_normalized)
      throw std::runtime_error("HTTP float-WAV roundtrip changed sample bits");
    Write(output / "http-normalized.f32", http_normalized);
    auto normalized = v::NormalizeWaveform(resampled);
    // Exactly the first GPU BF16 store, with round-to-nearest/even. Audio is
    // already finite; no half-precision neural computation occurs on the CPU.
    for (auto& sample : normalized) {
      auto bits = std::bit_cast<std::uint32_t>(sample);
      bits += 0x7fffU + ((bits >> 16) & 1U);
      sample = std::bit_cast<float>(bits & 0xffff0000U);
    }
    Write(output / "input.f32", normalized);
    Write(output / "resampled.f32", resampled);
    auto receipt = gufo::json::Value::object();
    receipt["source_audio"] = args.at("--audio");
    receipt["source_rate"] = std::int64_t(uploaded.sample_rate);
    receipt["model_rate"] = std::int64_t(v::kRate);
    receipt["audio_samples"] = std::int64_t(resampled.size());
    receipt["duration"] = double(resampled.size()) / v::kRate;
    receipt["padded_samples"] = std::int64_t(normalized.size());
    receipt["audio_tokens"] = std::int64_t(normalized.size() / v::kHop);
    receipt["input_boundary"] = "Gufo HTTP DecodeTranscriptionAudio/ResampleMono/FloatWav/RunnerDecode, RMS/peak, BF16RNE";
    std::ofstream manifest(output / "input-receipt.json");
    manifest << receipt.dump() << '\n';
    if (!manifest)
      throw std::runtime_error("input receipt write failed");
    std::cout << "Exact native HTTP input boundary captured\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
