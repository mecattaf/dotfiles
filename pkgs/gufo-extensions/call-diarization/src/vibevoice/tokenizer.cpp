#include "tokenizer.hpp"

#include <array>
#include <cmath>
#include <iomanip>
#include <locale>
#include <sstream>
#include <stdexcept>
namespace gufo::models::vibevoice {
Tokenizer::Tokenizer(const std::filesystem::path& directory) {
  auto root = ReadJson(directory / "tokenizer.json");
  // ByteLevel's decoder only joins byte-mapped token strings. Its encoder-only
  // add_prefix_space/use_regex flags are serialized as true by HF but do not
  // alter decode(). Adapt only these documented inert decoder attributes for
  // the public Gufo loader's conservative shared encoder/decoder check.
  const auto* decoder = root.find("decoder");
  if (!decoder || decoder->member_str("type") != "ByteLevel")
    throw std::invalid_argument(
        "VibeVoice tokenizer requires ByteLevel decoder");
  auto normalized_decoder = json::Value::object();
  normalized_decoder["type"] = "ByteLevel";
  normalized_decoder["add_prefix_space"] = false;
  normalized_decoder["use_regex"] = false;
  normalized_decoder["trim_offsets"] = true;
  root["decoder"] = std::move(normalized_decoder);
  std::string error;
  impl_ = tokenization::QwenTokenizer::CreateFromTokenizerJson(root.dump(),
                                                               152064, &error);
  if (!impl_)
    throw std::invalid_argument("VibeVoice tokenizer: " + error);
  if (const auto* added = root.find("added_tokens"))
    for (const auto& token : added->items())
      if (const auto* special = token.find("special");
          special && special->as_bool())
        special_.insert(static_cast<std::uint32_t>(token.member_size("id")));
  // The exact checkpoint assigns these three spellings to the injection slots.
  for (const auto& [spelling, id] :
       std::array<std::pair<std::string_view, std::uint32_t>, 3>{
           {{"<|object_ref_start|>", 151646},
            {"<|object_ref_end|>", 151647},
            {"<|box_start|>", 151648}}}) {
    const auto encoded = impl_->Encode(spelling);
    if (encoded != std::vector<std::uint32_t>{id})
      throw std::invalid_argument("unexpected VibeVoice audio special token");
  }
}
std::vector<std::uint32_t> Tokenizer::Encode(std::string_view text) const {
  return impl_->Encode(text);
}
std::vector<std::uint32_t> Tokenizer::Prompt(std::size_t count, double seconds,
                                             std::string_view context) const {
  if (!count || !std::isfinite(seconds) || seconds <= 0 ||
      context.size() > 16384)
    throw std::invalid_argument("invalid VibeVoice prompt metadata");
  const std::string prefix =
      "<|im_start|>system\nYou are a helpful assistant that transcribes audio "
      "input into text output in JSON "
      "format.<|im_end|>\n<|im_start|>user\n<|object_ref_start|>";
  auto ids = impl_->Encode(prefix);
  ids.insert(ids.end(), count, kAudioToken);
  std::ostringstream suffix;
  suffix.imbue(std::locale::classic());
  suffix << "<|object_ref_end|>\nThis is a " << std::fixed
         << std::setprecision(2) << seconds << " seconds audio";
  if (!context.empty())
    suffix << ", with extra info: " << context
           << "\n\nPlease transcribe it with these keys: Start time, End time, "
              "Speaker ID, Content";
  else
    suffix << ", please transcribe it with these keys: Start time, End time, "
              "Speaker ID, Content";
  suffix << "<|im_end|>\n";
  const auto tail = impl_->Encode(suffix.str());
  ids.insert(ids.end(), tail.begin(), tail.end());
  return ids;
}
std::string Tokenizer::Decode(std::span<const std::uint32_t> ids,
                              bool skip) const {
  if (!skip)
    return impl_->Decode(ids);
  std::vector<std::uint32_t> kept;
  kept.reserve(ids.size());
  for (auto id : ids)
    if (!special_.contains(id))
      kept.push_back(id);
  return impl_->Decode(kept);
}
}  // namespace gufo::models::vibevoice
