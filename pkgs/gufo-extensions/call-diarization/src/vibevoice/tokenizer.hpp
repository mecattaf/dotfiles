#pragma once
#include "model_files.hpp"
#include <gufo/ext/families/qwen/text/tokenizer.hpp>
#include <set>
namespace gufo::models::vibevoice {
class Tokenizer {
public:
  explicit Tokenizer(const std::filesystem::path &directory);
  std::vector<std::uint32_t> Prompt(std::size_t audio_tokens, double seconds,
                                    std::string_view context) const;
  std::string Decode(std::span<const std::uint32_t> ids,
                     bool skip_special) const;

private:
  std::unique_ptr<gufo::tokenization::QwenTokenizer> impl_;
  std::set<std::uint32_t> special_;
};
} // namespace gufo::models::vibevoice
