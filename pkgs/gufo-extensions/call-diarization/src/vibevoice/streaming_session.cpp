#include "streaming_session.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <limits>
#include <regex>
#include <stdexcept>

namespace gufo::models::vibevoice {
namespace {
constexpr std::size_t kChunkSamples = kStreamingFrames * kHop;
constexpr std::size_t kWindowSamples = (kStreamingFrames + kStreamingLookaheadFrames) * kHop;
constexpr std::size_t kChunkBudget = 256;
std::string Trim(std::string_view text) {
  while (!text.empty() && std::isspace(static_cast<unsigned char>(text.front())))
    text.remove_prefix(1);
  while (!text.empty() && std::isspace(static_cast<unsigned char>(text.back())))
    text.remove_suffix(1);
  return std::string(text);
}
}  // namespace

StreamingSession::StreamingSession(std::unique_ptr<StreamingBackend> backend, std::uint32_t rate,
                                   std::string context, std::optional<std::size_t> budget,
                                   ext::CancellationCheck cancelled)
    : backend_(std::move(backend)), input_rate_(rate), resampler_(rate, kRate),
      budget_(budget), cancelled_(std::move(cancelled)) {
  if (!backend_ || rate < 8000 || rate > 192000 || (budget_ && !*budget_))
    throw std::invalid_argument("invalid streaming VibeVoice backend/rate/budget");
  Stop();
  backend_->Begin(context, [this] { return failed_ || (cancelled_ && cancelled_()); });
}
void StreamingSession::Stop() const {
  if (failed_ || (cancelled_ && cancelled_()))
    throw std::runtime_error("streaming VibeVoice session cancelled or failed");
}
bool StreamingSession::Fail(std::string* error, const std::exception& failure) {
  failed_ = true;
  if (error)
    *error = failure.what();
  return false;
}
bool StreamingSession::Push(std::span<const float> samples, const Text& on_text, std::string* error) {
  try {
    Stop();
    if (finished_)
      throw std::logic_error("streaming VibeVoice Push after Finish");
    if (samples.size() > 3600ULL * input_rate_ - input_samples_)
      throw std::length_error("streaming VibeVoice session exceeds one hour; no automatic reset");
    if (!std::all_of(samples.begin(), samples.end(), [](float v) { return std::isfinite(v); }))
      throw std::invalid_argument("nonfinite streaming VibeVoice audio");
    input_samples_ += samples.size();
    std::vector<float> ready;
    resampler_.Push(samples, &ready);
    received_samples_ += ready.size();
    pending_.insert(pending_.end(), ready.begin(), ready.end());
    Process(false, on_text);
    return true;
  } catch (const std::exception& failure) {
    return Fail(error, failure);
  }
}
bool StreamingSession::Finish(const Text& on_text, std::string* error) {
  try {
    Stop();
    if (finished_)
      return true;
    std::vector<float> ready;
    resampler_.Finish(&ready);
    received_samples_ += ready.size();
    pending_.insert(pending_.end(), ready.begin(), ready.end());
    Process(true, on_text);
    finished_ = true;
    return true;
  } catch (const std::exception& failure) {
    return Fail(error, failure);
  }
}
void StreamingSession::Process(bool final, const Text& on_text) {
  while ((!final && pending_.size() >= kWindowSamples) ||
         (final && next_sample_ < received_samples_)) {
    Stop();
    if (budget_ && output_tokens_ >= *budget_) {
      exhausted_ = true;
      return;
    }
    std::vector<float> window(kWindowSamples, 0);
    std::copy_n(pending_.begin(), std::min(pending_.size(), window.size()), window.begin());
    const auto maximum = budget_ ? std::min(kChunkBudget, *budget_ - output_tokens_) : kChunkBudget;
    const auto noise_values = 1ULL + (kStreamingFrames + kStreamingLookaheadFrames) * 64ULL;
    if (rng_offset_ > std::numeric_limits<std::uint64_t>::max() - noise_values)
      throw std::overflow_error("streaming VibeVoice noise counter overflow");
    auto output = backend_->Step(window, rng_offset_, maximum,
                                  [this] { return failed_ || (cancelled_ && cancelled_()); });
    Stop();
    if (output.ids.size() > maximum)
      throw std::runtime_error("streaming VibeVoice backend exceeded its chunk budget");
    rng_offset_ += noise_values;
    output_tokens_ += output.ids.size();
    incomplete_ |= output.incomplete;
    StreamingChunk chunk;
    static_cast<StreamingChunkOutput&>(chunk) = std::move(output);
    chunk.start = static_cast<double>(next_sample_) / kRate;
    chunk.end = static_cast<double>(std::min(next_sample_ + kChunkSamples, received_samples_)) / kRate;
    text_ += chunk.text;
    chunks_.push_back(std::move(chunk));
    const auto consumed = std::min(kChunkSamples, pending_.size());
    pending_.erase(pending_.begin(), pending_.begin() + static_cast<std::ptrdiff_t>(consumed));
    next_sample_ += kChunkSamples;
    const auto& text = chunks_.back().text;
    if (!text.empty() && on_text && !on_text(text))
      throw std::runtime_error("streaming VibeVoice consumer cancelled");
  }
}
std::string StreamingSession::raw_text() const {
  std::string raw;
  for (const auto& chunk : chunks_)
    raw += chunk.raw_text;
  return raw;
}
std::vector<std::uint32_t> StreamingSession::generated_ids() const {
  std::vector<std::uint32_t> ids;
  ids.reserve(output_tokens_);
  for (const auto& chunk : chunks_)
    ids.insert(ids.end(), chunk.ids.begin(), chunk.ids.end());
  return ids;
}
std::vector<ext::TranscriptionSegment> StreamingSession::segments() const {
  // Match only the model's explicit Speaker N: convention, with a single
  // namespace across the retained decoder session. A tag split across chunk
  // boundaries still belongs to the model. Everything else stays unknown.
  static const std::regex speaker("Speaker\\s+([0-9]+)\\s*:", std::regex::icase);
  struct Range { std::size_t first, end; std::optional<std::string> speaker; };
  std::vector<Range> ranges;
  std::size_t first = 0;
  std::optional<std::string> current;
  for (std::sregex_iterator it(text_.begin(), text_.end(), speaker), end; it != end; ++it) {
    const auto at = static_cast<std::size_t>(it->position());
    ranges.push_back({first, at, current});
    current = "speaker:" + (*it)[1].str();
    first = at + static_cast<std::size_t>(it->length());
  }
  ranges.push_back({first, text_.size(), current});
  std::vector<ext::TranscriptionSegment> segments;
  std::size_t offset = 0;
  for (const auto& chunk : chunks_) {
    const auto end = offset + chunk.text.size();
    for (const auto& range : ranges) {
      const auto begin = std::max(offset, range.first), finish = std::min(end, range.end);
      if (begin < finish) {
        auto text = Trim(std::string_view(text_).substr(begin, finish - begin));
        if (!text.empty())
          segments.push_back({chunk.start, chunk.end, std::move(text), range.speaker});
      }
    }
    offset = end;
  }
  return segments;
}
}  // namespace gufo::models::vibevoice
