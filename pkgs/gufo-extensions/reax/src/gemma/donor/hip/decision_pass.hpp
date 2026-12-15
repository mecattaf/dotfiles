// SPDX-License-Identifier: Apache-2.0
// REAX decision-pass memory of the vendored Gemma 4 executor: the exact
// scratch and KV layout of a decision executor (Executor's PassAllocator
// constructor and CreateDecisionCache) and its MLP row chunks. No HIP, so
// CPU tests and admission arithmetic can include it.
#ifndef REAX_GEMMA_DONOR_HIP_DECISION_PASS_HPP_
#define REAX_GEMMA_DONOR_HIP_DECISION_PASS_HPP_

#include <algorithm>
#include <cstddef>
#include <cstdint>

namespace reax::gemma::native_donor::rocm {

/// Row widths (values) that size a decision executor's buffers.
struct DecisionWidths {
  std::uint32_t hidden;     ///< residual row
  std::uint32_t ffn;        ///< dense MLP row
  std::uint32_t max_q;      ///< widest query row (heads * head_dim)
  std::uint32_t max_kv;     ///< widest K or V projection row
  std::uint32_t max_key;    ///< widest K cache row (Executor::KeyWidths)
  std::uint32_t max_value;  ///< widest V cache row
};

/// Gemma 4 31B (REAX Utopia and Karpo): 32 query heads of 512 (global) or
/// 256 (sliding), 16 sliding KV heads of 256, 4 global KV heads of 512 whose
/// keys keep 2 * 64 rotated dims.
inline constexpr DecisionWidths kDense31BWidths{5376, 21504, 32 * 512,
                                                16 * 256, 16 * 256, 16 * 256};

/// Rows of the dense MLP chunk buffers (gate/up, GeGLU and the binary16 down
/// input). Longer forwards run the MLP over chunks of at most this many rows.
inline constexpr std::uint32_t kDecisionMlpRows = 4096;
/// Chunk boundaries fall on the binary16 GEMMs' 128-row token tiles, so every
/// row keeps the tile position it has in one whole-forward launch.
inline constexpr std::uint32_t kDecisionTokenTile = 128;
/// Every buffer starts on the executor's 256-byte alignment.
inline constexpr std::size_t kDecisionBufferAlign = 256;
/// Each PassAllocator take is a whole number of 2 MiB pages.
inline constexpr std::size_t kDecisionTakeAlign = std::size_t{2} << 20;

[[nodiscard]] constexpr std::size_t DecisionAlignUp(std::size_t n,
                                                    std::size_t align) noexcept {
  return (n + align - 1) / align * align;
}

/// Rows of every MLP chunk of an n-row decision forward but the last, which
/// takes the remainder. Up to kDecisionMlpRows rows the MLP runs whole (one
/// chunk, the original launch). Past that it splits into
/// ceil(n / kDecisionMlpRows) chunks of near-equal size rounded up to the
/// token tile, so every chunk, the last included, keeps at least 1,921 rows
/// (n = 4,097): above the 96 rows DenseF16GeGluGemm needs and the 1,024 rows
/// from which DenseF16Gemm keeps the same planned kernel as the whole launch.
[[nodiscard]] constexpr std::uint32_t DecisionMlpChunk(std::uint32_t rows) noexcept {
  if (rows <= kDecisionMlpRows) {
    return rows;
  }
  const std::uint32_t chunks = (rows + kDecisionMlpRows - 1) / kDecisionMlpRows;
  const std::uint32_t even = (rows + chunks - 1) / chunks;
  return (even + kDecisionTokenTile - 1) / kDecisionTokenTile * kDecisionTokenTile;
}

/// Byte offsets of a decision executor's scratch and KV slabs for up to
/// `rows` rows. Only the buffers a whole-branch binary16-prefill forward
/// touches exist: no FP32 attention or GeGLU rows, Q8_1 staging, split
/// attention partials, WMMA decode packs or logits.
struct DecisionLayout {
  std::uint32_t rows;      ///< whole-forward rows
  std::uint32_t mlp_rows;  ///< rows of the MLP chunk buffers
  std::size_t tokens, logit_index, key_ends, x, h, q, k, v, o, x_half, hsel,
      gate, up, mlp_half;
  std::size_t scratch;  ///< one take: every buffer above, whole 2 MiB pages
  std::size_t value_slab;  ///< offset of the V slab in the cache take
  std::size_t cache;  ///< one take: K slab then V slab, whole 2 MiB pages
  [[nodiscard]] constexpr std::size_t total() const noexcept {
    return scratch + cache;
  }
};

[[nodiscard]] constexpr DecisionLayout PlanDecision(const DecisionWidths& w,
                                                    std::uint32_t rows) noexcept {
  DecisionLayout l{};
  l.rows = rows;
  l.mlp_rows = std::min(rows, kDecisionMlpRows);
  const std::size_t n = rows;
  const std::size_t c = l.mlp_rows;
  constexpr std::size_t f = sizeof(float);
  constexpr std::size_t half = 2;
  std::size_t at = 0;
  const auto take = [&at](std::size_t bytes) {
    const std::size_t here = at;
    at += DecisionAlignUp(bytes, kDecisionBufferAlign);
    return here;
  };
  l.tokens = take(n * sizeof(std::int32_t));
  // ReadDecisionHidden gathers one marker row at a time.
  l.logit_index = take(sizeof(std::uint32_t));
  l.key_ends = take(n * sizeof(std::uint32_t));
  l.x = take(n * w.hidden * f);
  l.h = take(n * w.hidden * f);
  l.q = take(n * w.max_q * f);
  // [q | k | v] rows of the fused projection (Executor's Plan).
  l.k = take(n * (w.max_q + 2 * std::size_t{w.max_kv}) * f);
  l.v = l.k + n * w.max_kv * f;
  l.o = take(n * w.hidden * f);
  // Binary16 projection inputs outside the MLP: the normed residual rows and
  // the attention output (heads * head_dim).
  l.x_half = take(n * std::max(w.hidden, w.max_q) * half);
  l.hsel = take(std::size_t{w.hidden} * f);
  // FP32 [gate | up] chunk rows (or the fused GEMM's binary16 GeGLU rows).
  l.gate = take(c * 2 * w.ffn * f);
  l.up = l.gate + c * w.ffn * f;
  // Binary16 down-projection input of the unfused GeGLU routes.
  l.mlp_half = take(c * w.ffn * half);
  l.scratch = DecisionAlignUp(at, kDecisionTakeAlign);
  // Every layer's K aliases one slab and its V another: a decision forward
  // writes positions [0, rows) of a layer and reads only those, in that layer.
  l.value_slab =
      DecisionAlignUp(n * w.max_key * half, kDecisionBufferAlign);
  l.cache = DecisionAlignUp(
      l.value_slab +
          DecisionAlignUp(n * w.max_value * half, kDecisionBufferAlign),
      kDecisionTakeAlign);
  return l;
}

/// Device bytes a decision executor of `rows` rows and its cache take.
[[nodiscard]] constexpr std::uint64_t DecisionPassBytes(const DecisionWidths& w,
                                                        std::uint32_t rows) noexcept {
  return PlanDecision(w, rows).total();
}

}  // namespace reax::gemma::native_donor::rocm

#endif  // REAX_GEMMA_DONOR_HIP_DECISION_PASS_HPP_
