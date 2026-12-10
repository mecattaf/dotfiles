#pragma once
#include "device.hpp"
#include <functional>
#include <optional>

namespace gufo::models::vibevoice::hip {
struct AudioTrace {
  std::vector<float> acoustic, semantic, projected;
};
struct AudioNoiseOptions {
  std::uint64_t seed{0};
  bool sample{true};
  // Diagnostic-only exact additive noise captured from the official model.
  // This isolates arithmetic from different RNG stream layouts.
  std::span<const float> captured_additive_noise;
};
class AudioEncoder {
public:
  explicit AudioEncoder(std::shared_ptr<DeviceWeights> weights);
  ~AudioEncoder();
  const float *Encode(std::span<const float> normalized_padded,
                      const AudioNoiseOptions &noise,
                      const std::function<bool()> &cancelled,
                      AudioTrace *trace = nullptr);
  std::size_t tokens() const;

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
} // namespace gufo::models::vibevoice::hip
