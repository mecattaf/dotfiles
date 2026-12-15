// SPDX-License-Identifier: Apache-2.0
#pragma once

#include "core.hpp"

#include <gufo/ext/families/qwen/text/tokenizer.hpp>

#include <cstddef>
#include <string>
#include <vector>

namespace reax::d3 {
struct Row {
  Question question;
  std::string prompt;
  std::vector<std::uint32_t> ids;
  std::size_t state_end;
};
// D3's header-v1 System One rendering. It uses Gufo's native Qwen chat
// formatter and tokenizer, retaining the checkpoint's answer-code order.
std::vector<Row> Encode(const Value& request,
                         const gufo::tokenization::QwenTokenizer& tokenizer,
                         const std::vector<std::string>& codes,
                         std::size_t maximum_context_tokens);
}  // namespace reax::d3
