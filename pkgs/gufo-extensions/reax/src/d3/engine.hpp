// SPDX-License-Identifier: MIT
#pragma once

#include <gufo/ext/gguf_reader.hpp>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <span>
#include <stdexcept>
#include <vector>

#include "../pass_allocator.hpp"
#include "artifact.hpp"
#include "source.hpp"

namespace reax::d3 {
struct LayerTrace {
  std::size_t layer;
  // Residual x+y after this layer's MLP, flattened [questions,5120].
  // Matches the boundary of the reference PplxEngine._trace diagnostic.
  std::vector<float> question_residuals;
};

// Where each activation buffer of one D3 pass sits inside the single device
// block that Engine::Reserve takes. Offsets are bytes from the block start;
// each buffer starts on a kAlignment boundary. Weights are not in it.
struct PassLayout {
  // Tokens one pass may hold, rounded up to whole 256-row GEMM tiles.
  std::size_t rows = 0;
  // Rows the feed-forward buffers hold. Longer passes run the feed-forward in
  // chunks of this many rows.
  std::size_t ffn_rows = 0;
  std::size_t ids = 0, x = 0, y = 0, q = 0, k = 0, v = 0, gate_values = 0,
              wide = 0, mixed = 0, alpha = 0, beta = 0, packed = 0,
              ffn_gate = 0, ffn_up = 0, input = 0, segments = 0, starts = 0,
              spans = 0, memory = 0, positions = 0, rope = 0;
  std::size_t bytes = 0;  // the whole block
};

namespace pass {
// D3-Ultra's shape as the pass buffers see it; engine.hip checks these
// against the shape it computes with.
inline constexpr std::size_t kHidden = 5120;
inline constexpr std::size_t kFfn = 17408;
inline constexpr std::size_t kAttention = 24 * 256;   // query heads x head size
inline constexpr std::size_t kKeysValues = 4 * 256;   // key-value heads x head size
inline constexpr std::size_t kValueHeads = 48;        // recurrent
inline constexpr std::size_t kRecurrentSize = 128;    // recurrent key and value size
inline constexpr std::size_t kInner = kValueHeads * kRecurrentSize;
inline constexpr std::size_t kQkv = (2 * 16 * kRecurrentSize) + kInner;
// Largest token count one pass accepts (the release's per-item packed cap).
inline constexpr std::size_t kMaximumTokens = 100000;
inline constexpr std::size_t kTileRows = 256;
inline constexpr std::size_t kAlignment = std::size_t{64} << 10;
// Passes up to the ordinary pack cap run the feed-forward in one piece, as
// before. Only longer single items (up to kMaximumTokens) run it in chunks of
// this many rows, a multiple of kTileRows, so every token keeps its place in
// its GEMM tile and the outputs are the same bits.
inline constexpr std::size_t kFfnChunkRows = 24576;
// Device copy of the RoPE position table header (gufo's DeviceRope).
inline constexpr std::size_t kRopeBytes = 256;

constexpr std::size_t RoundUp(std::size_t value, std::size_t step) {
  return (value + step - 1) / step * step;
}

// The pass layout for up to `rows` tokens. rows 0 gives an empty layout.
constexpr PassLayout Layout(std::size_t rows) {
  if (rows > kMaximumTokens)
    throw std::invalid_argument("a D3 pass holds at most 100000 tokens");
  PassLayout out;
  if (rows == 0)
    return out;
  const std::size_t c = RoundUp(rows, kTileRows);
  out.rows = c;
  out.ffn_rows = std::min(c, kFfnChunkRows);
  std::size_t at = 0;
  const auto take = [&](std::size_t& offset, std::size_t bytes) {
    offset = at;
    at = RoundUp(at + bytes, kAlignment);
  };
  constexpr std::size_t f32 = 4, f16 = 2;
  take(out.ids, c * sizeof(std::uint32_t));
  take(out.x, c * kHidden * f32);
  take(out.y, c * kHidden * f32);
  take(out.q, c * kAttention * f32);
  take(out.k, c * kKeysValues * f32);
  take(out.v, c * kKeysValues * f32);
  take(out.gate_values, c * kAttention * f32);
  take(out.wide, c * 2 * kAttention * f32);
  take(out.mixed, c * kQkv * f32);
  take(out.alpha, c * kValueHeads * f32);
  take(out.beta, c * kValueHeads * f32);
  take(out.packed, c * 2 * kKeysValues * f16);  // keys, then values
  take(out.ffn_gate, out.ffn_rows * kFfn * f32);
  take(out.ffn_up, out.ffn_rows * kFfn * f16);
  // The widest 16-bit multiply input is the attention gate's output. It also
  // holds the 8-bit (Q8_1) input of a quantized ssm_out; engine.hip checks
  // that against Gufo's own size at every Reserve.
  take(out.input, c * kAttention * f16);
  take(out.segments, c * sizeof(std::int32_t));
  take(out.starts, c * sizeof(std::int32_t));
  take(out.spans, (c + 1) * 2 * sizeof(std::int32_t));
  take(out.memory, kValueHeads * kRecurrentSize * kRecurrentSize * f32);
  take(out.positions, c * 3 * sizeof(std::int32_t));
  take(out.rope, kRopeBytes);
  out.bytes = at;
  return out;
}
}  // namespace pass

// Text-only native D3 constituent. No provider is registered by this class.
// Requires a validated D3 GGUF plus its trained FP32 readout, not PPLX weights.
//
// The weights and the pass workspace have separate lifetimes. The constructor
// uploads the weights once. Reserve points the activation buffers at one
// block of device memory sized for the pass, so changing capacity never
// uploads weights again.
class Engine {
public:
  static constexpr std::size_t kMaximumTokens = pass::kMaximumTokens;
  // Uploads the weights of `source` only (a converted GGUF through
  // OpenGgufSource, or the official part directory through OpenPartSource,
  // which derives tensors one at a time). Reserve before the first Scores.
  explicit Engine(std::shared_ptr<const WeightSource> source);
  // The weights, then Reserve(maximum_tokens) in memory the engine owns.
  Engine(std::shared_ptr<const WeightSource> source, std::size_t maximum_tokens);
  // The same over a converted GGUF: Engine(OpenGgufSource(reader, precision)).
  explicit Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
                  ArtifactPrecision precision = ArtifactPrecision::kReference16);
  // The weights, then Reserve(maximum_tokens) in memory the engine owns.
  Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
           std::size_t maximum_tokens,
           ArtifactPrecision precision = ArtifactPrecision::kReference16);
  ~Engine();
  Engine(const Engine&) = delete;
  Engine& operator=(const Engine&) = delete;

  // Where each buffer of a pass of up to `rows` tokens sits in its block.
  static constexpr PassLayout Layout(std::size_t rows) {
    return pass::Layout(rows);
  }
  // Exactly the device bytes Reserve(rows, allocator) takes, in one Take():
  // per token rounded up to whole 256-row tiles, 309,664 bytes (205,216 plus
  // a fixed 24,576-row feed-forward share beyond 24,576 tokens), plus 3 MiB of
  // recurrent memory and alignment. Throws std::invalid_argument above
  // kMaximumTokens; 0 for rows 0.
  static constexpr std::size_t PassBytes(std::size_t rows) {
    return pass::Layout(rows).bytes;
  }
  // Points every activation buffer at allocator.Take(PassBytes(rows)), for
  // passes of 1..rows tokens. Weights are untouched. The workspace stays valid
  // until the allocator's owner resets it: Reserve again before the next pass
  // after that. Synchronizes the device first, so work another member queued
  // on the same memory has finished.
  void Reserve(std::size_t rows, reax::PassAllocator& allocator);
  // The same, from a device block this engine owns (through the same Take
  // path). The block is replaced only when it is smaller than PassBytes(rows);
  // Reserve with an allocator frees it.
  void Reserve(std::size_t rows);
  // Tokens one pass may hold: the last Reserve's rows, 0 before any.
  std::size_t Capacity() const;
  // Device bytes of the uploaded weights (constant after construction).
  std::uint64_t ResidentBytes() const;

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
