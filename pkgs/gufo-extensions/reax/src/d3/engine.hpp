// SPDX-License-Identifier: MIT
#pragma once

#include <gufo/ext/gguf_reader.hpp>

#include <cstddef>
#include <cstdint>
#include <memory>
#include <span>
#include <vector>

#include "artifact.hpp"

namespace reax::d3 {
struct LayerTrace {
  std::size_t layer;
  // Residual x+y after this layer's MLP, flattened [questions,5120].
  // Matches the boundary of the reference PplxEngine._trace diagnostic.
  std::vector<float> question_residuals;
};
// Text-only native D3 constituent. No provider is registered by this class.
// Requires a validated D3 GGUF plus its trained FP32 readout, not PPLX weights.
class Engine {
public:
  Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
           std::size_t maximum_tokens,
           ArtifactPrecision precision = ArtifactPrecision::kReference16);
  ~Engine();
  // Shared state then isolated question branches. ends[0] is the state end;
  // each following end is one question. Every question's last token is read.
  // Returns uncalibrated FP32 logits [questions,255].
  std::vector<std::vector<float>> Scores(
      std::span<const std::uint32_t> prompt,
      std::span<const std::uint32_t> ends);
  // Explicit numerical diagnostic. It copies only question readout rows,
  // adds no production trace state and writes no files. final_hidden, when
  // given, receives each question row after the final norm, BF16-rounded
  // exactly as the trained readout consumes it ([questions][5120]).
  std::vector<std::vector<float>> TraceScores(
      std::span<const std::uint32_t> prompt,
      std::span<const std::uint32_t> ends,
      std::vector<LayerTrace>& trace,
      std::vector<std::vector<float>>* final_hidden = nullptr);
private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
}  // namespace reax::d3
