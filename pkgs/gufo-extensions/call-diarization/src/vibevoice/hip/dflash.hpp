#pragma once

#include <functional>

#include "device.hpp"

namespace gufo::models::vibevoice::hip {
// Optional native proposal graph. It never selects accepted target output;
// exact target verification and explicit cache-frontier commit own that task.
// One owning decoder serializes all calls; no callback outlives a call.
class DFlash {
public:
  DFlash(std::shared_ptr<DeviceWeights> target,
         std::shared_ptr<DeviceWeights> draft, std::size_t capacity);
  ~DFlash();
  void Reset();
  void Capture(std::size_t layer, const float* hidden, std::size_t rows,
               std::size_t position, hipStream_t source_stream,
               bool defer_commit = false,
               const std::function<bool()>& cancelled = {});
  void CommitCaptured(std::size_t rows,
                      const std::function<bool()>& cancelled = {});
  void AppendTaps(const void* bf16_taps, std::size_t rows, std::size_t position,
                  hipStream_t source_stream,
                  const std::function<bool()>& cancelled = {});
  std::vector<std::uint32_t> Propose(
      std::uint32_t anchor, const std::function<bool()>& cancelled = {});
  void Truncate(std::size_t frontier);
  std::size_t ContextTokens() const;

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
}  // namespace gufo::models::vibevoice::hip
