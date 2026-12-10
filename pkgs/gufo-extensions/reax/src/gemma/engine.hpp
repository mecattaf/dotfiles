// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "decision_contract.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <memory>
#include <string>

namespace reax::gemma {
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
  [[nodiscard]] std::vector<std::vector<float>> Forward(
      const Layout& source, std::span<const std::uint32_t> option_counts);
 private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
} // namespace reax::gemma
