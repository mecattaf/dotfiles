// Bounded native qualification tool, not a server or a second inference path.
#include <chrono>
#include <fstream>
#include <iostream>
#include <map>

#include "../../src/vibevoice/hip/audio_encoder.hpp"
#include "../../src/vibevoice/hip/text_decoder.hpp"
#include "../../src/vibevoice/streaming_runner.hpp"
#include "../../src/vibevoice/streaming_session.hpp"
#include "../../src/vibevoice/tokenizer.hpp"

namespace vv = gufo::models::vibevoice;
namespace json = gufo::json;
namespace {
template<class T> std::vector<T> Read(const std::string& path) {
  std::ifstream input(path, std::ios::binary | std::ios::ate);
  if (!input) throw std::runtime_error("cannot read trace input " + path);
  const auto bytes = input.tellg();
  if (bytes < 0 || bytes > 16 * 1024 * 1024 || bytes % sizeof(T))
    throw std::invalid_argument("invalid streaming trace input size");
  std::vector<T> values(static_cast<std::size_t>(bytes) / sizeof(T));
  input.seekg(0);
  input.read(reinterpret_cast<char*>(values.data()), bytes);
  if (!input) throw std::runtime_error("short trace input");
  return values;
}
template<class T> void Write(const std::filesystem::path& path, const std::vector<T>& values) {
  if (std::filesystem::exists(path)) throw std::runtime_error("trace file already exists");
  std::ofstream output(path, std::ios::binary);
  output.write(reinterpret_cast<const char*>(values.data()), values.size() * sizeof(T));
  if (!output) throw std::runtime_error("trace output failed");
}
json::Value Ids(std::span<const std::uint32_t> ids) {
  auto array = json::Value::array();
  for (const auto id : ids) array.push_back(static_cast<std::int64_t>(id));
  return array;
}
}  // namespace
int main(int argc, char** argv) {
  try {
    std::map<std::string, std::string> args;
    for (int i = 1; i < argc; i += 2)
      if (i + 1 == argc || !args.emplace(argv[i], argv[i + 1]).second)
        throw std::invalid_argument("expected unique --name value options");
    const auto audio = Read<float>(args.at("--input"));
    constexpr auto chunk_samples = vv::kStreamingFrames * vv::kHop;
    constexpr auto window_samples = (vv::kStreamingFrames + vv::kStreamingLookaheadFrames) * vv::kHop;
    if (audio.size() != 2 * chunk_samples)
      throw std::invalid_argument("trace requires exactly two logical chunks of original24k audio");
    const auto output = std::filesystem::path(args.at("--out"));
    if (!std::filesystem::create_directory(output)) throw std::runtime_error("output must be new");
    auto result = json::Value::object();
    result["mode"] = args.at("--mode");
    result["chunks"] = json::Value::array();
    const auto started = std::chrono::steady_clock::now();
    const auto maximum = std::stoull(args.at("--max-new"));
    if (args.at("--mode") == "live") {
      gufo::ext::AsrRunnerOptions options;
      options.model_root = args.at("--model");
      options.maximum_context_tokens = 65536;
      options.provider_options["--vibevoice-noise-seed"] = std::int64_t(42);
      std::string error;
      auto runner = gufo::models::vibevoice_streaming::CreateRunner(options, &error);
      if (!runner) throw std::runtime_error(error);
      auto live = runner->CreateLiveTranscription(24000, &error);
      if (!live) throw std::runtime_error(error);
      std::string delivered;
      auto callback = [&](std::string_view delta) { delivered += delta; return true; };
      for (std::size_t first = 0; first < audio.size(); first += 4096)
        if (!live->Push(std::span(audio).subspan(first, std::min<std::size_t>(4096, audio.size() - first)), callback, &error))
          throw std::runtime_error(error);
      if (!live->Finish(callback, &error)) throw std::runtime_error(error);
      const auto* session = dynamic_cast<const vv::StreamingSession*>(live.get());
      if (!session || session->chunks().size() != 2 || delivered != live->text())
        throw std::runtime_error("public nativeLiveAPI did not retain two incremental chunks");
      result["text"] = live->text();
      result["backend"] = runner->BackendName();
      result["incomplete"] = session->incomplete();
      result["raw_model_text"] = session->raw_text();
      for (const auto& chunk : session->chunks()) {
        auto value = json::Value::object();
        value["start"] = chunk.start; value["end"] = chunk.end;
        value["text"] = chunk.text; value["raw_text"] = chunk.raw_text;
        value["ids"] = Ids(chunk.ids); value["incomplete"] = chunk.incomplete;
        result["chunks"].push_back(std::move(value));
      }
    } else if (args.at("--mode") == "replay") {
      const auto noise = Read<float>(args.at("--noise"));
      if (noise.size() != 2 * 26 * 64) throw std::invalid_argument("two-window noise shape differs");
      auto files = std::make_shared<vv::ModelFiles>(args.at("--model"), &vv::ValidateStreamingConfig, &vv::StreamingTensorName);
      auto weights = std::make_shared<vv::hip::DeviceWeights>(files);
      vv::Tokenizer tokenizer(args.at("--model"));
      vv::hip::AudioEncoder encoder(weights, {.round_connector_input_before_bias = true});
      vv::hip::TextDecoder decoder(weights, 65536);
      const auto prompt = tokenizer.Encode(vv::StreamingPrompt({}));
      decoder.Begin(prompt);
      result["prompt_cached_tokens"] = decoder.CachedTokens();
      std::size_t expected_cache = prompt.size();
      for (std::size_t index = 0; index < 2; ++index) {
        std::vector<float> window(window_samples, 0);
        const auto first = index * chunk_samples;
        std::copy_n(audio.begin() + static_cast<std::ptrdiff_t>(first), std::min(window.size(), audio.size() - first), window.begin());
        vv::hip::AudioTrace trace;
        const auto* features = encoder.Encode(window,
            {.seed=42, .rng_offset=index * 1665, .sample=true,
             .captured_additive_noise=std::span(noise).subspan(index * 26 * 64, 26 * 64)}, {}, &trace);
        const auto prefix = "chunk" + std::to_string(index);
        Write(output / (prefix + "-acoustic.f32"), trace.acoustic);
        Write(output / (prefix + "-semantic.f32"), trace.semantic);
        Write(output / (prefix + "-projected.f32"), trace.projected);
        vv::hip::Buffer<float> official;
        if (args.contains("--projected-dir")) {
          const auto projected = Read<float>((std::filesystem::path(args.at("--projected-dir")) / (prefix + "-projected.f32")).string());
          if (projected.size() != 26 * vv::kHidden) throw std::invalid_argument("official projection shape differs");
          official.Reset(projected.size());
          vv::hip::Check(hipMemcpy(official.get(), projected.data(), projected.size() * sizeof(float), hipMemcpyHostToDevice), "upload official streaming features");
          features = official.get();
        }
        decoder.AppendAudio(features, 26, vv::kStreamingSpeechStart, vv::kStreamingSpeechEnd);
        const auto decoded = decoder.DecodeChunk(maximum, vv::kStreamingChunkEnd, vv::kStreamingEos);
        expected_cache += 28 + decoded.ids.size() + 1;
        if (decoder.CachedTokens() != expected_cache || decoded.cached_tokens != expected_cache)
          throw std::runtime_error("native decoder did not retain exact prompt/audio/text/chunk-end KV accounting");
        auto value = json::Value::object();
        auto selected_ids = decoded.ids;
        if (decoded.reached_chunk_end) selected_ids.push_back(vv::kStreamingChunkEnd);
        else if (decoded.reached_eos) selected_ids.push_back(vv::kStreamingEos);
        value["ids"] = Ids(decoded.ids); value["cached_tokens"] = decoded.cached_tokens;
        value["selected_ids"] = Ids(selected_ids);
        value["text"] = tokenizer.Decode(decoded.ids, true);
        value["raw_text"] = tokenizer.Decode(selected_ids, false);
        value["reached_chunk_end"] = decoded.reached_chunk_end;
        value["reached_eos"] = decoded.reached_eos;
        value["incomplete"] = decoded.incomplete;
        result["chunks"].push_back(std::move(value));
      }
    } else throw std::invalid_argument("mode must be live or replay");
    result["wall_seconds"] = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    result["timing_kind"] = "chunk_bounds";
    std::ofstream receipt(output / "result.json");
    receipt << result.dump() << '\n';
    if (!receipt) throw std::runtime_error("trace receipt write failed");
    std::cout << "Native streaming trace complete\n";
    return 0;
  } catch (const std::exception& failure) {
    std::cerr << failure.what() << '\n';
    return 1;
  }
}
