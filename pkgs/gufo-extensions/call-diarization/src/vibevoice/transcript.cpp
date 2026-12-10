#include <cctype>
#include <cmath>
#include <gufo/ext/json.hpp>
#include <stdexcept>

#include "transcript.hpp"

namespace gufo::models::vibevoice {
namespace {
std::string_view Trim(std::string_view s) {
  while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front())))
    s.remove_prefix(1);
  while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back())))
    s.remove_suffix(1);
  return s;
}
std::string_view Payload(std::string_view s) {
  s = Trim(s);
  if (s.starts_with("assistant"))
    s = Trim(s.substr(9));
  return s;
}
std::string Text(const json::Value& row) {
  const auto* c = row.find("Content");
  if (!row.is_object() || !c || !c->is_string())
    throw std::invalid_argument(
        "VibeVoice record requires original Content string");
  return c->str();
}
void Append(std::string& text, std::string_view content) {
  if (!text.empty())
    text += ' ';
  text.append(content);
}
bool KnownNonlexicalEvent(std::string_view content) {
  content = Trim(content);
  return content == "[Silence]" || content == "[Environmental Sounds]" ||
         content == "[Human Sounds]" || content == "[Music]" ||
         content == "[Footsteps]" || content == "[Noise]";
}
std::optional<std::string> Speaker(const json::Value& row) {
  const auto* v = row.find("Speaker");
  if (!v || v->is_null())
    return {};
  if (v->is_string()) {
    if (v->str().empty())
      throw std::invalid_argument("empty native speaker");
    return v->str();
  }
  if (v->is_number() && std::isfinite(v->as_double()) && v->as_double() >= 0 &&
      std::floor(v->as_double()) == v->as_double())
    return v->dump();
  throw std::invalid_argument("invalid native VibeVoice speaker");
}
}  // namespace
void ParseTranscript(std::string_view decoded, double duration,
                     ext::TranscriptionResult* result) {
  if (!result || !std::isfinite(duration) || duration < 0)
    throw std::invalid_argument("invalid transcript destination/duration");
  const auto root = json::parse(Payload(decoded));
  if (!root.is_array())
    throw std::invalid_argument("VibeVoice output is not a JSON array");
  std::vector<ext::TranscriptionSegment> segments;
  std::string text;
  for (const auto& row : root.items()) {
    const auto content = Text(row);
    const auto* a = row.find("Start");
    const auto* b = row.find("End");
    if (!a || !b || !a->is_number() || !b->is_number())
      throw std::invalid_argument(
          "VibeVoice record requires native numeric Start/End");
    const double start = a->as_double(), end = b->as_double();
    if (!std::isfinite(start) || !std::isfinite(end) || start < 0 ||
        end < start || end > duration)
      throw std::invalid_argument(
          "VibeVoice native timestamp outside audio bounds");
    if (start == end && !KnownNonlexicalEvent(content))
      throw std::invalid_argument(
          "VibeVoice zero-duration record requires a known nonlexical event");
    segments.push_back({start, end, content, Speaker(row)});
    Append(text, content);
  }
  result->text = std::string(Trim(text));
  result->segments = std::move(segments);
  result->segment_timestamp_source = ext::TranscriptionTimestampSource::kNative;
}
std::string CompletePrefixText(std::string_view decoded) {
  auto s = Payload(decoded);
  if (s.empty() || s.front() != '[')
    return {};
  std::string text;
  std::size_t first = 1;
  while (first < s.size()) {
    while (
        first < s.size() &&
        (std::isspace(static_cast<unsigned char>(s[first])) || s[first] == ','))
      ++first;
    if (first == s.size() || s[first] != '{')
      break;
    std::size_t depth = 0, end = first;
    bool quoted = false, escaped = false, complete = false;
    for (; end < s.size(); ++end) {
      const char c = s[end];
      if (quoted) {
        if (escaped)
          escaped = false;
        else if (c == '\\')
          escaped = true;
        else if (c == '"')
          quoted = false;
        continue;
      }
      if (c == '"')
        quoted = true;
      else if (c == '{' || c == '[')
        ++depth;
      else if (c == '}' || c == ']') {
        if (!depth)
          return text;
        if (--depth == 0) {
          ++end;
          complete = true;
          break;
        }
      }
    }
    if (!complete)
      break;
    try {
      const auto row = json::parse(s.substr(first, end - first));
      Append(text, Text(row));
    } catch (const std::exception&) {
      break;
    }
    first = end;
  }
  return std::string(Trim(text));
}
}  // namespace gufo::models::vibevoice
