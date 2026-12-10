// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "core.hpp"
#include "decision_contract.hpp"
#include "tokenizer.hpp"

namespace reax::gemma {
// Bind sidecar code order to the trained head's immutable GGUF row order.
void ValidateSidecar(const gufo::core::GgufReader& reader, const Value& config);
struct Sequence {
  std::vector<Question> questions;
  std::vector<std::uint32_t> counts;
  Layout layout;
};
class Protocol {
 public:
  Protocol(const reax::gemma::native_donor::Tokenizer& tokenizer,
           const Value& decision_config);
  [[nodiscard]] std::vector<Sequence> Encode(const Value& request,
                                               std::uint32_t maximum_tokens) const;
 private:
  using Ids = std::vector<std::int32_t>;
  [[nodiscard]] Ids Text(const std::string& value) const;
  [[nodiscard]] Ids Instruction(const Value& raw_question) const;
  [[nodiscard]] Ids Branch(const Question& question, const Value& raw) const;
  const reax::gemma::native_donor::Tokenizer& tokenizer_;
  std::vector<std::string> specials_;
  Ids labels_, prefix_, tail_, header_, item_, newline_, context_, question_, options_, open_, close_;
};
} // namespace reax::gemma
