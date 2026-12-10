// SPDX-License-Identifier: MIT
// Read-only access to the safetensors shards of an official REAX part
// directory. The mapping, the header parse through Gufo's checked reader and
// the extent checks follow the pattern of mecattaf/unlimited-svg-gufo-extension
// (model_files.cpp). Nothing here reads the environment, starts a process or
// touches the network; payload pages are only touched by the caller.
#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <gufo/ext/gguf_reader.hpp>
#include <gufo/ext/json.hpp>
#include <gufo/ext/platform/mapped_file.hpp>
#include <gufo/ext/safetensors.hpp>
#include <initializer_list>
#include <map>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace reax::common {

/// Reads a small JSON document (config.json, an index, tokenizer.json) of at
/// most `max_bytes`. Throws std::runtime_error naming the file on any failure.
[[nodiscard]] gufo::json::Value ReadJsonFile(const std::filesystem::path& path,
                                             std::size_t max_bytes);

/// Exact widening of one little-endian BF16 value.
[[nodiscard]] float Bf16ToFloat(std::uint16_t bits) noexcept;

/// One tensor of a mapped shard. `bytes` lies inside the mapping and spans
/// exactly the element count times the element size.
struct SafetensorsTensor {
  std::string_view name;
  gufo::safetensors::Dtype dtype{gufo::safetensors::Dtype::kU8};
  std::span<const std::uint64_t> shape;
  std::span<const std::byte> bytes;
  std::uint32_t shard{0};        ///< Index into the shard list.
  std::uint64_t file_offset{0};  ///< Offset of `bytes` inside that file.

  [[nodiscard]] std::uint64_t Elements() const noexcept;
  /// "BF16[5376, 21504]" for messages.
  [[nodiscard]] std::string Describe() const;
};

/// Maps safetensors files read-only and indexes their tensors by name. Every
/// header is checked by gufo::safetensors::Parse, and each tensor's extent is
/// checked again against its mapping: ordered offsets inside the file and a
/// byte length equal to the element count times the element size. A tensor
/// name may appear in only one shard.
class SafetensorsFiles {
 public:
  struct Shard {
    std::filesystem::path path;
    const std::uint8_t* data{nullptr};
    std::size_t size{0};
    gufo::platform::PlatformFile file{gufo::platform::kInvalidFile};
  };

  /// Maps `files`, plain file names inside `directory`, in the given order.
  SafetensorsFiles(std::filesystem::path directory, std::vector<std::string> files);
  /// The shards that `index_name` (model.safetensors.index.json) names. The
  /// index's weight_map must name exactly the tensors the shards hold, each
  /// in the shard that holds it.
  [[nodiscard]] static SafetensorsFiles FromIndex(
      std::filesystem::path directory,
      std::string_view index_name = "model.safetensors.index.json");

  SafetensorsFiles(SafetensorsFiles&&) noexcept;
  SafetensorsFiles& operator=(SafetensorsFiles&&) noexcept;
  SafetensorsFiles(const SafetensorsFiles&) = delete;
  SafetensorsFiles& operator=(const SafetensorsFiles&) = delete;
  ~SafetensorsFiles();

  [[nodiscard]] const SafetensorsTensor* Find(std::string_view name) const noexcept;
  /// Throws std::runtime_error when `name` is absent.
  [[nodiscard]] const SafetensorsTensor& Require(std::string_view name) const;
  /// Also throws unless the dtype and the shape (outermost first, as the file
  /// spells it) are exactly these.
  [[nodiscard]] const SafetensorsTensor& Require(
      std::string_view name, gufo::safetensors::Dtype dtype,
      std::initializer_list<std::uint64_t> shape) const;
  /// Every tensor, shard by shard in header order.
  [[nodiscard]] std::span<const SafetensorsTensor> Tensors() const noexcept {
    return tensors_;
  }
  [[nodiscard]] std::size_t ShardCount() const noexcept;
  [[nodiscard]] Shard ShardAt(std::size_t index) const;
  /// The "__metadata__" entries of one shard, in header order.
  [[nodiscard]] std::span<const std::pair<std::string, std::string>> Metadata(
      std::size_t shard) const;
  /// The shards as Gufo weight-upload regions: SafetensorsTensor::shard and
  /// file_offset address them like GGUF tensors address their regions.
  [[nodiscard]] std::vector<gufo::core::GgufMappedRegion> MappedRegions() const;
  [[nodiscard]] const std::filesystem::path& Directory() const noexcept {
    return directory_;
  }

 private:
  struct ShardState;
  std::filesystem::path directory_;
  std::vector<std::unique_ptr<ShardState>> shards_;
  std::vector<SafetensorsTensor> tensors_;
  std::map<std::string_view, std::size_t, std::less<>> by_name_;
};

}  // namespace reax::common
