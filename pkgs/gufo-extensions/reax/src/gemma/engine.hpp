// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "decision_contract.hpp"
#include "hip/decision_pass.hpp"
#include "pass_allocator.hpp"
#include "source.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <cstdint>
#include <memory>
#include <span>
#include <string>
#include <vector>

namespace reax::gemma {
// Explicit diagnostic of one virtual branch (see TRACES.md).
struct BranchTrace {
  std::uint32_t virtual_tokens = 0, shared_rows = 0, marker = 0;
  // [60][5376]: each decoder layer's output residual at the marker row.
  std::vector<float> layers;
  // [5376]: final-norm output at the marker row, FP32 before BF16 rounding.
  std::vector<float> final_hidden;
  // [255]: dedicated-head logits before softcap and temperature.
  std::vector<float> logits;
};
// The native Gemma 4 31B decision engine in two lifetimes. Its weights
// (artifact reader, bound tensors, device copies, readout head) are uploaded
// once per Engine and never depend on capacity. Its workspace (executor
// scratch and the decision KV slabs, PassBytes(rows) in total) serves whole
// virtual branches of up to `capacity()` tokens; Reserve rebuilds only the
// workspace, so capacity changes never reload weights.
class Engine {
 public:
  // Uploads the weights of `source` only: Forward needs a Reserve first. The
  // source is an official part directory (OpenPartSource: Utopia quantized to
  // Q8_0 one tensor at a time, Karpo's packed NVFP4 verbatim) or a converted
  // GGUF (OpenGgufSource). There is no tied-LM-head substitute for the
  // source's dedicated F32 readout.
  explicit Engine(std::shared_ptr<const WeightSource> source);
  // The same over a converted GGUF, which must carry exact REAX checkpoint
  // metadata: Engine(OpenGgufSource(reader, its reax.part)).
  explicit Engine(std::shared_ptr<const gufo::core::GgufReader> reader);
  // Uploads the weights and reserves `max_tokens` rows of engine-owned pass
  // memory (Reserve(max_tokens)).
  Engine(std::shared_ptr<const WeightSource> source, std::uint32_t max_tokens);
  // Uploads the weights and reserves `max_tokens` rows of engine-owned pass
  // memory (Reserve(max_tokens)).
  explicit Engine(const std::string& model, std::uint32_t max_tokens = 4096);
  Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
           std::uint32_t max_tokens);
  ~Engine();
  Engine(const Engine&) = delete;
  Engine& operator=(const Engine&) = delete;

  // Exact device bytes Reserve(rows, pass) takes from `pass`: two takes of
  // whole 2 MiB pages (executor scratch; K and V slabs). Capacity-dependent
  // pass memory is nothing else; the weights are ResidentBytes().
  [[nodiscard]] static std::uint64_t PassBytes(std::uint32_t rows) {
    return native_donor::rocm::DecisionPassBytes(
        native_donor::rocm::kDense31BWidths, rows);
  }
  // Drops any workspace, then builds one for whole virtual branches of up to
  // `rows` (1..32768) tokens from `pass`. It stays valid until the owner of
  // `pass` resets it, or until the next Reserve or Release. Throws
  // std::runtime_error when `pass` refuses.
  void Reserve(std::uint32_t rows, PassAllocator& pass);
  // Same, from device memory the engine allocates itself and frees with the
  // workspace.
  void Reserve(std::uint32_t rows);
  // Drops the workspace (and frees engine-owned pass memory); weights stay.
  void Release();
  // Rows the current workspace serves (0 without one).
  [[nodiscard]] std::uint32_t capacity() const;
  // Device bytes of the uploaded weights.
  [[nodiscard]] std::uint64_t ResidentBytes() const;
  // The device bytes an upload of `source` will hold, from tensor metadata
  // alone (no payload read): what ResidentBytes() returns after the load.
  [[nodiscard]] static std::uint64_t WeightBytes(const WeightSource& source);

  // One whole original karpo layout; output order matches source.markers.
  // With trace, also one BranchTrace per marker; probabilities are unchanged.
  [[nodiscard]] std::vector<std::vector<float>> Forward(
      const Layout& source, std::span<const std::uint32_t> option_counts,
      std::vector<BranchTrace>* trace = nullptr);
 private:
  struct Weights;
  struct Workspace;
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
} // namespace reax::gemma
