#pragma once

#include <filesystem>
#include <functional>
#include <gufo/ext/json.hpp>
#include <gufo/ext/platform/mapped_file.hpp>
#include <gufo/ext/safetensors.hpp>
#include <map>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace gufo::models::vibevoice {

inline constexpr std::size_t kHidden = 3584;
inline constexpr std::size_t kHop = 3200;
inline constexpr std::uint32_t kRate = 24000;
inline constexpr std::uint32_t kAudioToken = 151648;
inline constexpr std::uint32_t kEosToken = 151643;

struct TensorView {
  gufo::safetensors::Dtype dtype{};
  std::vector<std::uint64_t> shape;
  std::span<const std::byte> bytes;
};

gufo::json::Value ReadJson(const std::filesystem::path& path);
void ValidateConfig(const gufo::json::Value& config);
void ValidateGenerationConfig(const gufo::json::Value& config);
bool Probe(std::string_view directory);
enum class NoiseMode { kSample, kMean };
NoiseMode ParseNoiseMode(std::string_view value);
enum class AttentionMode { kEager, kMath, kAotriton };
AttentionMode ParseAttentionMode(std::string_view value);
std::string_view AttentionModeName(AttentionMode mode);

// Owns immutable mappings; discovery reads only bounded metadata, never HIP.
class ModelFiles {
public:
  using ConfigValidator = std::function<void(const gufo::json::Value&)>;
  using NameMapper = std::function<std::string(std::string_view)>;
  explicit ModelFiles(std::filesystem::path directory);
  // Model-family variants supply their own strict config validation and map
  // canonical runtime names to the original checkpoint's tensor hierarchy.
  // The default constructor retains the offline config+EOS contract.
  ModelFiles(std::filesystem::path directory, ConfigValidator validator,
             NameMapper mapper);

  ModelFiles(const ModelFiles&) = delete;
  ModelFiles& operator=(const ModelFiles&) = delete;
  TensorView Find(std::string_view name) const;
  bool Contains(std::string_view name) const;
  const std::filesystem::path& directory() const { return directory_; }

private:
  struct Shard {
    gufo::platform::ReadOnlyMappedFile mapping;
    gufo::safetensors::Header header;
  };
  struct Location {
    std::size_t shard, tensor;
  };
  std::filesystem::path directory_;
  NameMapper name_mapper_;
  std::vector<Shard> shards_;
  std::map<std::string, Location, std::less<>> tensors_;
};

// Exact documented preprocessing: mono24k, -25dBFS RMS, peak protection,
// right padding to hop3200. The return preserves the original sample count.
std::vector<float> NormalizeWaveform(std::span<const float> audio);

}  // namespace gufo::models::vibevoice
