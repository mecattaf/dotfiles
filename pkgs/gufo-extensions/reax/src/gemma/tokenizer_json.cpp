// SPDX-License-Identifier: Apache-2.0
#include "tokenizer_json.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

#include "common/safetensors_files.hpp"

namespace reax::gemma {
namespace {

using native_donor::TokenId;
using native_donor::TokenType;
using Vocabulary = native_donor::Tokenizer::Vocabulary;

// tokenizer.json is 32,169,626 bytes in the release; tokenizer_config.json 3.7 kB.
constexpr std::size_t kMaxTokenizerJson = std::size_t{128} << 20U;
constexpr std::size_t kMaxSmallJson = std::size_t{4} << 20U;

// Gemma4Model.set_vocab renders these as USER_DEFINED so chat parsers see them.
constexpr std::array<std::string_view, 7> kVisibleTokens = {
    "<|channel>",       "<channel|>",       "<|tool_call>", "<tool_call|>",
    "<|tool_response>", "<tool_response|>", "<|\"|>"};

[[noreturn]] void Fail(const std::string& message) {
  throw std::runtime_error("reax Gemma tokenizer.json: " + message);
}

const gufo::json::Value& Field(const gufo::json::Value& object, const char* name,
                               const char* where) {
  const auto* value = object.find(name);
  if (value == nullptr) {
    Fail(std::string(where) + " has no " + name);
  }
  return *value;
}

std::string StringField(const gufo::json::Value& object, const char* name,
                        const char* where) {
  const auto& value = Field(object, name, where);
  if (!value.is_string()) {
    Fail(std::string(where) + "." + name + " is not a string");
  }
  return value.str();
}

bool IsNullOrAbsent(const gufo::json::Value& object, const char* name) {
  const auto* value = object.find(name);
  return value == nullptr || value->is_null();
}

// A JSON integer id in [0, limit).
TokenId Id(const gufo::json::Value& value, std::size_t limit, const std::string& what) {
  constexpr auto kBad = std::numeric_limits<std::size_t>::max();
  const auto id = value.as_size(kBad);
  if (!value.is_number() || id == kBad || id >= limit) {
    Fail(what + " is not a token id below " + std::to_string(limit));
  }
  return static_cast<TokenId>(id);
}

bool IsByteToken(std::string_view text) {
  const auto hex = [](char c) {
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
  };
  return text.size() == 6 && text.substr(0, 3) == "<0x" && hex(text[3]) && hex(text[4]) &&
         text[5] == '>';
}

// gguf-py SpecialVocab: merges given as pairs join with one space, and a
// space inside a part is written as U+0120.
std::string MergePart(const std::string& part) {
  std::string out;
  out.reserve(part.size());
  for (const char c : part) {
    if (c == ' ') {
      out += "\xC4\xA0";
    } else {
      out += c;
    }
  }
  return out;
}

// The tokenizer the donor implements (llama.cpp's gemma4 vocabulary): BPE
// with byte fallback over text whose spaces are U+2581, split after spaces.
void CheckFamily(const gufo::json::Value& root) {
  const auto& model = Field(root, "model", "tokenizer.json");
  if (!model.is_object() || StringField(model, "type", "model") != "BPE") {
    Fail("model.type is not BPE");
  }
  const auto* fallback = model.find("byte_fallback");
  if (fallback == nullptr || !fallback->is_bool() || !fallback->as_bool()) {
    Fail("model.byte_fallback must be true");
  }
  const auto* ignore = model.find("ignore_merges");
  if (ignore != nullptr && !ignore->is_null() && (!ignore->is_bool() || ignore->as_bool())) {
    Fail("model.ignore_merges must be false");
  }
  if (!IsNullOrAbsent(model, "continuing_subword_prefix") ||
      !IsNullOrAbsent(model, "end_of_word_suffix") || !IsNullOrAbsent(model, "dropout")) {
    Fail("model has a subword prefix, suffix or dropout");
  }
  const auto& decoder = Field(root, "decoder", "tokenizer.json");
  if (!decoder.is_object() || StringField(decoder, "type", "decoder") != "Sequence") {
    Fail("decoder.type is not Sequence");
  }
  const auto& normalizer = Field(root, "normalizer", "tokenizer.json");
  const auto* pattern = normalizer.is_object() ? normalizer.find("pattern") : nullptr;
  if (!normalizer.is_object() || StringField(normalizer, "type", "normalizer") != "Replace" ||
      pattern == nullptr || !pattern->is_object() ||
      StringField(*pattern, "String", "normalizer.pattern") != " " ||
      StringField(normalizer, "content", "normalizer") != "\xE2\x96\x81") {
    Fail("normalizer is not Replace(' ', U+2581)");
  }
  const auto& pre = Field(root, "pre_tokenizer", "tokenizer.json");
  const auto* split = pre.is_object() ? pre.find("pattern") : nullptr;
  if (!pre.is_object() || StringField(pre, "type", "pre_tokenizer") != "Split" ||
      split == nullptr || !split->is_object() ||
      StringField(*split, "String", "pre_tokenizer.pattern") != " " ||
      StringField(pre, "behavior", "pre_tokenizer") != "MergedWithPrevious") {
    Fail("pre_tokenizer is not Split(' ', MergedWithPrevious)");
  }
}

}  // namespace

Vocabulary VocabularyFromTokenizerJson(const std::filesystem::path& tokenizer_json,
                                       const std::filesystem::path& tokenizer_config_json) {
  const auto root = common::ReadJsonFile(tokenizer_json, kMaxTokenizerJson);
  if (!root.is_object()) {
    Fail("not a JSON object");
  }
  CheckFamily(root);
  const auto& model = *root.find("model");
  const auto& vocab = Field(model, "vocab", "model");
  if (!vocab.is_object() || vocab.empty() || vocab.size() > 0x7fffffffU) {
    Fail("model.vocab is not a non-empty object");
  }
  const std::size_t n = vocab.size();
  Vocabulary v;
  v.tokens.assign(n, std::string());
  std::vector<bool> seen(n, false);
  for (const auto& [text, value] : vocab.members()) {
    const auto id = static_cast<std::size_t>(Id(value, n, "model.vocab[" + text + "]"));
    if (seen[id]) {
      Fail("model.vocab assigns id " + std::to_string(id) + " twice");
    }
    seen[id] = true;
    v.tokens[id] = text;
  }
  // n distinct ids below n: every id is present.

  const auto& merges = Field(model, "merges", "model");
  if (!merges.is_array()) {
    Fail("model.merges is not an array");
  }
  v.merges.reserve(merges.size());
  for (const auto& merge : merges.items()) {
    if (merge.is_string()) {
      v.merges.push_back(merge.str());
    } else if (merge.is_array() && merge.size() == 2 && merge.items()[0].is_string() &&
               merge.items()[1].is_string()) {
      v.merges.push_back(MergePart(merge.items()[0].str()) + " " +
                         MergePart(merge.items()[1].str()));
    } else {
      Fail("model.merges holds an entry that is neither \"a b\" nor [a, b]");
    }
  }

  // Added tokens must already be vocabulary entries: the converter appends
  // only added tokens past the base vocabulary, and this release has none.
  std::vector<bool> special(n, false);
  std::unordered_map<std::string, TokenId> added_by_text;
  const auto& added = Field(root, "added_tokens", "tokenizer.json");
  if (!added.is_array()) {
    Fail("added_tokens is not an array");
  }
  for (const auto& token : added.items()) {
    if (!token.is_object()) {
      Fail("added_tokens holds a non-object");
    }
    const auto content = StringField(token, "content", "added_tokens[]");
    const auto id = Id(Field(token, "id", "added_tokens[]"), n, "added token " + content);
    if (v.tokens[static_cast<std::size_t>(id)] != content) {
      Fail("added token " + content + " differs from model.vocab at id " +
           std::to_string(id));
    }
    const auto* flag = token.find("special");
    if (flag == nullptr || !flag->is_bool()) {
      Fail("added token " + content + " has no boolean special flag");
    }
    special[static_cast<std::size_t>(id)] = flag->as_bool();
    added_by_text.emplace(content, id);
  }

  v.types.resize(n, TokenType::kNormal);
  for (std::size_t id = 0; id < n; ++id) {
    const auto& text = v.tokens[id];
    if (IsByteToken(text)) {
      v.types[id] = TokenType::kByte;
    } else if (special[id]) {
      v.types[id] = TokenType::kControl;
    }
    if (std::find(kVisibleTokens.begin(), kVisibleTokens.end(), text) != kVisibleTokens.end()) {
      v.types[id] = TokenType::kUserDefined;
    }
  }

  // SpecialVocab: tokenizer_config.json names each special token; its id is
  // that of the added token with the same content.
  const auto config = common::ReadJsonFile(tokenizer_config_json, kMaxSmallJson);
  if (!config.is_object()) {
    Fail("tokenizer_config.json is not a JSON object");
  }
  const auto special_id = [&](const char* key, bool required) -> TokenId {
    const auto* entry = config.find(key);
    if (entry == nullptr || entry->is_null()) {
      if (required) {
        Fail(std::string("tokenizer_config.json has no ") + key);
      }
      return -1;
    }
    std::string content;
    if (entry->is_string()) {
      content = entry->str();
    } else if (entry->is_object() && entry->find("content") != nullptr &&
               entry->find("content")->is_string()) {
      content = entry->find("content")->str();
    } else {
      Fail(std::string("tokenizer_config.json ") + key + " is not a token");
    }
    const auto found = added_by_text.find(content);
    if (found == added_by_text.end()) {
      Fail(std::string("tokenizer_config.json ") + key + " \"" + content +
           "\" is not an added token");
    }
    return found->second;
  };
  v.bos = special_id("bos_token", true);
  v.eos = special_id("eos_token", true);
  v.unknown = special_id("unk_token", false);
  v.pad = special_id("pad_token", false);
  v.add_bos = true;  // Gemma4Model.set_vocab: add_add_bos_token(True)
  return v;
}

std::unique_ptr<native_donor::Tokenizer> CreateTokenizerFromPart(
    const std::filesystem::path& part_directory) {
  auto vocabulary = VocabularyFromTokenizerJson(part_directory / "tokenizer.json",
                                                part_directory / "tokenizer_config.json");
  std::string error;
  auto tokenizer = native_donor::Tokenizer::Create(std::move(vocabulary), &error);
  if (!tokenizer) {
    Fail(error);
  }
  return tokenizer;
}

}  // namespace reax::gemma
