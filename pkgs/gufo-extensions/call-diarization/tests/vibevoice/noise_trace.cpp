// Finite GPU-only capture of the exact native additive VAE noise. No model or
// audio is evaluated here; callers own the exclusive external GPU lock.
#include <fstream>
#include <iostream>
#include <map>

#include "../../src/vibevoice/hip/audio_ops.hpp"
#include "../../src/vibevoice/hip/device.hpp"

namespace h = gufo::models::vibevoice::hip;
int main(int argc, char** argv) {
  try {
    std::map<std::string, std::string> args;
    for (int i = 1; i < argc; i += 2) {
      if (i + 1 == argc || !args.emplace(argv[i], argv[i + 1]).second)
        throw std::invalid_argument("expected unique --name value pairs");
    }
    const auto frames = std::stoull(args.at("--frames"));
    if (!frames || frames > 27000)
      throw std::invalid_argument("noise capture must be1..27000 frames");
    const auto seed = std::stoull(args.at("--seed"));
    const auto output = std::filesystem::path(args.at("--out"));
    if (std::filesystem::exists(output))
      throw std::invalid_argument("noise output already exists");
    h::Stream stream;
    h::Buffer<float> noise(frames * 64);
    h::Check(
        hipMemsetAsync(noise.get(), 0, noise.size() * sizeof(float), stream),
        "clear noise capture");
    h::AudioNoise(noise.get(), nullptr, noise.size(), seed, 0, stream, 0);
    std::vector<float> values(noise.size());
    h::Check(hipMemcpyAsync(values.data(), noise.get(),
                            values.size() * sizeof(float),
                            hipMemcpyDeviceToHost, stream),
             "read exact native noise");
    h::Check(hipStreamSynchronize(stream), "finish exact native noise capture");
    h::Check(hipGetLastError(), "noise kernel");
    std::ofstream out(output, std::ios::binary);
    out.write(reinterpret_cast<const char*>(values.data()),
              values.size() * sizeof(float));
    if (!out)
      throw std::runtime_error("noise write failed");
    std::cout << "Exact native additive noise captured; frames=" << frames
              << " seed=" << seed << "\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
