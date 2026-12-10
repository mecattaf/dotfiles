#pragma once

#include <gufo/ext/json.hpp>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace gufo::models::vibevoice {
inline constexpr std::size_t kStreamingFrames = 22;
inline constexpr std::size_t kStreamingLookaheadFrames = 4;
inline constexpr std::uint32_t kStreamingChunkEnd = 151665;
inline constexpr std::uint32_t kStreamingSpeechStart = 151646;
inline constexpr std::uint32_t kStreamingSpeechEnd = 151647;
inline constexpr std::uint32_t kStreamingEos = 151643;

void ValidateStreamingConfig(const json::Value& config);
void ValidateStreamingProcessor(const json::Value& config);
std::string StreamingTensorName(std::string_view canonical);
std::string StreamingPrompt(std::string_view context);
}  // namespace gufo::models::vibevoice
