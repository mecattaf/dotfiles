// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "decision_contract.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <cstdint>
#include <memory>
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
class Engine {
 public:
  // Converted Gemma4 GGUF must carry exact REAX checkpoint metadata and its
  // dedicated F32 reax.readout.weight; there is no tied-LM-head substitute.
  explicit Engine(const std::string& model, std::uint32_t max_tokens = 4096);
  Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
           std::uint32_t max_tokens);
  ~Engine();
  Engine(const Engine&) = delete;
  Engine& operator=(const Engine&) = delete;
  // One whole original karpo layout; output order matches source.markers.
  // With trace, also one BranchTrace per marker; probabilities are unchanged.
  [[nodiscard]] std::vector<std::vector<float>> Forward(
      const Layout& source, std::span<const std::uint32_t> option_counts,
      std::vector<BranchTrace>* trace = nullptr);
 private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
} // namespace reax::gemma
