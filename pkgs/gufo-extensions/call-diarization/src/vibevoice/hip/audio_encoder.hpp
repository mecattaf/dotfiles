#pragma once
#include <functional>
#include <optional>

#include "device.hpp"

namespace gufo::models::vibevoice::hip {
struct AudioTrace {
  std::vector<float> acoustic, semantic, projected;
};
struct AudioNoiseOptions {
  std::uint64_t seed{0};
  // Independent per-call draw range for a retained live session. Zero keeps
  // one scalar sigma for all chunks of an offline recording.
  std::uint64_t rng_offset{0};
  bool sample{true};
  // Diagnostic-only exact additive noise captured from the official model.
  // This isolates arithmetic from different RNG stream layouts.
  std::span<const float> captured_additive_noise;
};
struct AudioEncoderOptions {
  bool round_connector_input_before_bias{false};
};
class AudioEncoder {
public:
  explicit AudioEncoder(std::shared_ptr<DeviceWeights> weights,
                        AudioEncoderOptions options = {});
  ~AudioEncoder();
  const float* Encode(std::span<const float> normalized_padded,
                      const AudioNoiseOptions& noise,
                      const std::function<bool()>& cancelled,
                      AudioTrace* trace = nullptr);
  std::size_t tokens() const;

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
}  // namespace gufo::models::vibevoice::hip
