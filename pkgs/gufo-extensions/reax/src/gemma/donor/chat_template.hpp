// SPDX-License-Identifier: MIT
#ifndef GUFO_MODELS_GEMMA4_CHAT_TEMPLATE_HPP_
#define GUFO_MODELS_GEMMA4_CHAT_TEMPLATE_HPP_

#include <cstddef>
#include <gufo/ext/gguf_reader.hpp>
#include <gufo/ext/reasoning.hpp>
#include <gufo/ext/text.hpp>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace reax::gemma::native_donor {

struct ChatOptions {
  bool add_generation_prompt{true};
  /// Gemma 4 thinking is opt-in: the template default is off.
  bool enable_thinking{false};
  bool preserve_thinking{false};
  /// Serving only; the official template adds nothing here. With thinking off
  /// and a tool response last, close an empty thought block in the generation
  /// prompt: after an image result the model otherwise writes the block
  /// without its opening token, and it reaches the reply as text.
  bool close_thought_after_tool{false};
};

/// Resolves provider-neutral controls against the Gemma 4 template defaults.
/// Effort levels have no Gemma equivalent; any level other than minimal
/// enables thinking when it was not set explicitly.
[[nodiscard]] ChatOptions ResolveChatOptions(const ::gufo::ReasoningOptions& reasoning);

/// A byte range of a rendered prompt that holds request text: message
/// content, thoughts, tool declarations, call names and arguments, and tool
/// responses. Its special-token spellings are text, not special tokens.
struct ContentSpan {
  std::size_t offset{0};
  std::size_t size{0};
};

struct RenderedPrompt {
  std::string text;
  /// The request text's ranges in `text`, in order.
  std::vector<ContentSpan> content_spans;
  /// Byte offset where the generation prompt starts; equals text.size()
  /// without one. Everything before it is the stable conversation prefix.
  std::size_t generation_prompt_offset{0};
  /// Byte offset of the prefix the next request is expected to share: the
  /// generation prompt, or, when the prompt ends with a text-only user turn
  /// after a tool result or another user turn, the end of the turn before
  /// it. Agent clients send per-turn context there and replace it on the
  /// next request. A tool result stays inside its model turn, which the next
  /// request continues, so the boundary precedes that turn's closing marker.
  std::size_t stable_prefix_offset{0};
};

/// Compiled renderer of Unsloth's Gemma 4 chat template. The GGUF template
/// is only accepted when its SHA-256 matches a qualified revision; the Jinja
/// source is kept in reference/ as data.
///
/// Known, documented approximations of the Jinja source: message content
/// parts arrive flattened by the HTTP layer, JSON numbers render as Python
/// ints when integral (Python would print 5.0 for a float literal), text
/// parts between two images are trimmed as one segment, a string `const`
/// in a tool schema is shown as the equivalent one-value `enum` (the Jinja
/// source drops `const`), and a replayed thought ends directly at
/// `<channel|>`. The Jinja source adds a newline there that Gemma does not
/// generate, so a replayed tool turn could not reuse its cached tokens.
class ChatTemplate {
public:
  [[nodiscard]] static constexpr std::string_view
  UnslothTemplateSha256() noexcept {
    return "845f1ee48e39fc942fe190da9df6a1c5db229e17a96ea08966ad1c9274e73d1b";
  }
  [[nodiscard]] static constexpr std::string_view TemplateId() noexcept {
    return "gemma4-unsloth-845f1ee4";
  }

  [[nodiscard]] static bool ValidateGgufTemplate(
      const ::gufo::core::GgufReader& reader, std::string* error_msg = nullptr);

  [[nodiscard]] static std::optional<RenderedPrompt> Render(
      std::span<const ::gufo::ext::ChatMessage> messages,
      std::span<const ::gufo::ext::ChatTool> tools, const ChatOptions& options,
      std::string* error_msg = nullptr,
      std::vector<std::size_t>* image_offsets = nullptr);
};

/// Reasoning channel markup produced by the model.
inline constexpr std::string_view kChannelOpen = "<|channel>";
inline constexpr std::string_view kThoughtStart = "<|channel>thought\n";
inline constexpr std::string_view kThoughtEnd = "<channel|>";
inline constexpr std::string_view kToolCallStart = "<|tool_call>";
inline constexpr std::string_view kToolCallEnd = "<tool_call|>";
/// Rendered in place of each user image; the prompt builder replaces it with
/// the image's soft tokens. Render reports the byte offset of each one it
/// emits through `image_offsets`; without that output images are rejected.
inline constexpr std::string_view kImagePlaceholder = "<|image|>";
/// String delimiter of the tool-call argument syntax.
inline constexpr std::string_view kStringQuote = "<|\"|>";

}  // namespace reax::gemma::native_donor

#endif  // GUFO_MODELS_GEMMA4_CHAT_TEMPLATE_HPP_
