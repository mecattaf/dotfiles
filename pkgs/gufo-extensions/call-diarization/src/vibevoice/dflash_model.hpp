#pragma once

#include <array>

#include "model_files.hpp"

namespace gufo::models::vibevoice::dflash {
inline constexpr std::size_t kBlock = 8, kDraftLayers = 5,
                             kDraftIntermediate = 9472,
                             kDraftVocabulary = 32768;
inline constexpr std::array<std::size_t, 5> kTargetLayers{1, 7, 13, 19, 25};
inline constexpr std::uint32_t kMaskToken = 151662;
void ValidateConfig(const gufo::json::Value& config);
void ValidateTensors(const ModelFiles& files);
std::shared_ptr<ModelFiles> LoadFiles(const std::filesystem::path& path);
std::vector<std::uint32_t> ReadVocabulary(const TensorView& tensor);

struct Acceptance {
  std::vector<std::uint32_t> emitted;
  // Verified target input rows to retain. The last emitted token becomes the
  // next unfed anchor, so this equals emitted.size(), including on EOS/budget.
  std::size_t committed_rows{0};
  std::size_t accepted_proposals{0};
  bool reached_eos{false}, incomplete{false};
};
// Every output comes from the full-vocabulary target. Rejected speculative KV
// rows/taps must be discarded beyond committed_rows by the owning session.
Acceptance Accept(std::span<const std::uint32_t> proposals,
                  std::span<const std::uint32_t> target_after_each_row,
                  std::size_t remaining_budget, std::uint32_t eos = kEosToken);
}  // namespace gufo::models::vibevoice::dflash
