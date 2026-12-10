#pragma once
#include "device.hpp"
#include <functional>
namespace gufo::models::vibevoice::hip {
struct TextTrace {
  std::vector<float> layer0, logits;
};
class TextDecoder {
public:
  TextDecoder(std::shared_ptr<DeviceWeights> weights, std::size_t context);
  ~TextDecoder();
  std::vector<std::uint32_t> Generate(
      std::span<const std::uint32_t> prompt, const float *audio,
      std::size_t audio_tokens, std::size_t maximum_new_tokens,
      const std::function<bool()> &cancelled,
      const std::function<bool(std::span<const std::uint32_t>)> &on_tokens = {},
      TextTrace *trace = nullptr);

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
} // namespace gufo::models::vibevoice::hip
