// SPDX-License-Identifier: Apache-2.0
// The Gemma 4 vocabulary read straight from an official part directory's
// tokenizer.json and tokenizer_config.json, as llama.cpp's converter
// (conversion/gemma.py Gemma4Model.set_vocab at 1579b025: gguf-py LlamaHfVocab
// plus SpecialVocab) writes it into the GGUF the dev route reads.
#pragma once

#include <filesystem>
#include <memory>

#include "tokenizer.hpp"

namespace reax::gemma {

/// Tokens by id from model.vocab, "left right" merges in rank order, token
/// types (byte <0xXX> tokens BYTE; added tokens marked special CONTROL, except
/// the seven Gemma 4 tokens the converter keeps visible as USER_DEFINED;
/// everything else NORMAL), the bos/eos/pad/unk ids named by
/// tokenizer_config.json, and add_bos (always true for gemma4). Rejects a
/// tokenizer that is not the byte-fallback BPE with U+2581 spaces that the
/// donor tokenizer implements. Throws std::runtime_error.
[[nodiscard]] native_donor::Tokenizer::Vocabulary VocabularyFromTokenizerJson(
    const std::filesystem::path& tokenizer_json,
    const std::filesystem::path& tokenizer_config_json);

/// VocabularyFromTokenizerJson over `part_directory`, built with
/// Tokenizer::Create. Throws std::runtime_error.
[[nodiscard]] std::unique_ptr<native_donor::Tokenizer> CreateTokenizerFromPart(
    const std::filesystem::path& part_directory);

}  // namespace reax::gemma
