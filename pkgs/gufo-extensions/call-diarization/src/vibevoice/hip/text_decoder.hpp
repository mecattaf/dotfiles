#pragma once
#include <functional>

#include "device.hpp"
namespace gufo::models::vibevoice::hip {
class DFlash;
struct TextTrace {
  std::vector<float> layer0, logits;
  // Diagnostic-only raw logits, one vocabulary row per forced teacher step.
  // Each step runs the ordinary single-token decode using the preceding
  // teacher ID, so a teacher prefix never changes prefill arithmetic.
  std::vector<float> teacher_logits;
  std::size_t draft_cycles{0}, accepted_draft_tokens{0}, plain_steps{0};
};
struct ChunkDecodeResult {
  std::vector<std::uint32_t> ids;
  bool reached_chunk_end{false};
  bool reached_eos{false};
  bool incomplete{false};
  std::size_t cached_tokens{0};
};
class TextDecoder {
public:
  TextDecoder(std::shared_ptr<DeviceWeights> weights, std::size_t context,
              AttentionMode attention = AttentionMode::kEager);
  ~TextDecoder();
  std::vector<std::uint32_t> Generate(
      std::span<const std::uint32_t> prompt, const float* audio,
      std::size_t audio_tokens, std::size_t maximum_new_tokens,
      const std::function<bool()>& cancelled,
      const std::function<bool(std::span<const std::uint32_t>)>& on_tokens = {},
      TextTrace* trace = nullptr, DFlash* draft = nullptr);
  std::vector<std::uint32_t> TraceTeacher(
      std::span<const std::uint32_t> prompt, const float* audio,
      std::size_t audio_tokens, std::span<const std::uint32_t> teacher,
      TextTrace& trace, const std::function<bool()>& cancelled = {});
  std::vector<float> TraceVerification(
      std::span<const std::uint32_t> prompt, const float* audio,
      std::size_t audio_tokens, std::span<const std::uint32_t> inputs,
      const std::function<bool()>& cancelled = {});

  // Retained single-session KV interface for the actual Streaming7B family.
  // Calls are serialized by the owning session. A failure invalidates the
  // session until Begin/Reset; callbacks never outlive a call. No audio timing
  // or speaker label is invented here.
  void Begin(std::span<const std::uint32_t> prompt,
             const std::function<bool()>& cancelled = {});
  void AppendAudio(const float* embeddings, std::size_t audio_tokens,
                   std::uint32_t audio_bos, std::uint32_t audio_eos,
                   const std::function<bool()>& cancelled = {});
  ChunkDecodeResult DecodeChunk(
      std::size_t maximum_new_tokens, std::uint32_t chunk_end,
      std::uint32_t eos, const std::function<bool()>& cancelled = {},
      const std::function<bool(std::span<const std::uint32_t>)>& on_tokens =
          {});
  std::size_t ContextCapacity() const;
  std::size_t CachedTokens() const;
  void Reset();

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
}  // namespace gufo::models::vibevoice::hip
