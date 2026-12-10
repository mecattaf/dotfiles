#pragma once

#include <gufo/ext/asr.hpp>
#include <exception>
#include <memory>
#include <optional>

#include "model_files.hpp"
#include "streaming_model.hpp"
#include "streaming_resampler.hpp"

namespace gufo::models::vibevoice {
struct StreamingChunkOutput {
  std::string text, raw_text;
  std::vector<std::uint32_t> ids;
  bool incomplete{false};
};
struct StreamingChunk : StreamingChunkOutput {
  double start{}, end{};
};

// Thin ownership boundary for CPU contract tests and the native HIP session.
// Begin is called once; every Step advances the same decoder KV state.
class StreamingBackend {
public:
  virtual ~StreamingBackend() = default;
  virtual void Begin(std::string_view context, const ext::CancellationCheck& cancelled) = 0;
  virtual StreamingChunkOutput Step(std::span<const float> window, std::uint64_t rng_offset,
                                    std::size_t maximum, const ext::CancellationCheck& cancelled) = 0;
};

class StreamingSession final : public ext::LiveTranscription {
public:
  StreamingSession(std::unique_ptr<StreamingBackend> backend, std::uint32_t rate,
                    std::string context = {}, std::optional<std::size_t> total_budget = {},
                    ext::CancellationCheck cancelled = {});
  bool Push(std::span<const float> samples, const Text& on_text, std::string* error) override;
  bool Finish(const Text& on_text, std::string* error) override;
  const std::string& text() const override { return text_; }
  const std::vector<StreamingChunk>& chunks() const { return chunks_; }
  std::vector<ext::TranscriptionSegment> segments() const;
  std::string raw_text() const;
  std::vector<std::uint32_t> generated_ids() const;
  std::size_t audio_samples() const { return received_samples_; }
  std::size_t output_tokens() const { return output_tokens_; }
  bool incomplete() const { return incomplete_ || exhausted_ || failed_; }
  bool finished() const { return finished_; }

private:
  void Stop() const;
  void Process(bool final, const Text& on_text);
  bool Fail(std::string* error, const std::exception& failure);
  std::unique_ptr<StreamingBackend> backend_;
  std::uint32_t input_rate_;
  StreamingResampler resampler_;
  std::vector<float> pending_;
  std::vector<StreamingChunk> chunks_;
  std::string text_;
  std::optional<std::size_t> budget_;
  ext::CancellationCheck cancelled_;
  std::size_t input_samples_{}, received_samples_{}, next_sample_{}, output_tokens_{};
  std::uint64_t rng_offset_{};
  bool failed_{false}, finished_{false}, incomplete_{false}, exhausted_{false};
};
}  // namespace gufo::models::vibevoice
