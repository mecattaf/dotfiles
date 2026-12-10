// SPDX-License-Identifier: MIT
#include "common/safetensors_files.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <fstream>
#include <limits>
#include <set>
#include <stdexcept>
#include <system_error>

namespace reax::common {
namespace {

namespace st = gufo::safetensors;

[[noreturn]] void Fail(const std::string& message) {
  throw std::runtime_error("reax safetensors: " + message);
}

std::uint64_t CheckedMultiply(std::uint64_t left, std::uint64_t right,
                              std::string_view tensor) {
  if (right != 0 && left > std::numeric_limits<std::uint64_t>::max() / right) {
    Fail("tensor " + std::string(tensor) + " has a size that overflows 64 bits");
  }
  return left * right;
}

// A plain file name inside the part directory: no directory part, no
// traversal, the .safetensors extension.
void CheckFileName(const std::string& name) {
  const std::filesystem::path relative(name);
  if (name.empty() || relative.is_absolute() || relative.has_parent_path() ||
      relative.filename() != relative || name == "." || name == ".." ||
      relative.extension() != ".safetensors") {
    Fail("invalid shard file name \"" + name + "\"");
  }
}

// On top of Gufo's header checks: ordered offsets inside the mapped file and
// a byte length equal to the element count times the element size.
void CheckExtent(const st::Header& header, const st::Tensor& tensor,
                 std::uint64_t file_size, const std::filesystem::path& path) {
  const auto fail = [&](const char* what) {
    Fail(path.filename().string() + ": tensor " + tensor.name + ": " + what);
  };
  if (tensor.begin > tensor.end) {
    fail("its data offsets are reversed");
  }
  if (header.payload_offset > file_size ||
      tensor.end > file_size - header.payload_offset) {
    fail("its data lies past the end of the file");
  }
  const unsigned bits = st::Bits(tensor.dtype);
  if (bits == 0) {
    fail("its dtype has no size");
  }
  std::uint64_t elements = 1;
  if (std::find(tensor.shape.begin(), tensor.shape.end(), 0U) != tensor.shape.end()) {
    elements = 0;
  } else {
    for (const auto dimension : tensor.shape) {
      elements = CheckedMultiply(elements, dimension, tensor.name);
    }
  }
  const auto total_bits = CheckedMultiply(elements, bits, tensor.name);
  if (total_bits % 8 != 0) {
    fail("its elements do not fill whole bytes");
  }
  if (tensor.end - tensor.begin != total_bits / 8) {
    fail("its byte length differs from its shape and dtype");
  }
}

}  // namespace

gufo::json::Value ReadJsonFile(const std::filesystem::path& path, std::size_t max_bytes) {
  std::ifstream input(path, std::ios::binary);
  if (!input) {
    Fail("cannot open " + path.string());
  }
  std::string text;
  std::array<char, 65536> block{};
  while (input.read(block.data(), block.size()) || input.gcount() > 0) {
    const auto count = static_cast<std::size_t>(input.gcount());
    if (text.size() + count > max_bytes) {
      Fail(path.string() + " is larger than " + std::to_string(max_bytes) + " bytes");
    }
    text.append(block.data(), count);
  }
  if (input.bad()) {
    Fail("cannot read " + path.string());
  }
  try {
    return gufo::json::parse(text);
  } catch (const std::exception& error) {
    Fail(path.string() + " is not valid JSON: " + error.what());
  }
}

float Bf16ToFloat(std::uint16_t bits) noexcept {
  return std::bit_cast<float>(static_cast<std::uint32_t>(bits) << 16U);
}

std::uint64_t SafetensorsTensor::Elements() const noexcept {
  std::uint64_t elements = 1;
  for (const auto dimension : shape) {
    elements *= dimension;  // extents were checked for overflow at open
  }
  return elements;
}

std::string SafetensorsTensor::Describe() const {
  std::string text(st::Name(dtype));
  text += '[';
  for (std::size_t i = 0; i < shape.size(); ++i) {
    if (i != 0) {
      text += ", ";
    }
    text += std::to_string(shape[i]);
  }
  text += ']';
  return text;
}

struct SafetensorsFiles::ShardState {
  std::filesystem::path path;
  gufo::platform::ReadOnlyMappedFile mapping;
  st::Header header;
};

SafetensorsFiles::SafetensorsFiles(std::filesystem::path directory,
                                   std::vector<std::string> files)
    : directory_(std::move(directory)) {
  if (files.empty()) {
    Fail("no shard files named in " + directory_.string());
  }
  std::set<std::string> seen;
  for (const auto& name : files) {
    CheckFileName(name);
    if (!seen.insert(name).second) {
      Fail("shard " + name + " is named twice");
    }
    auto shard = std::make_unique<ShardState>();
    shard->path = directory_ / name;
    std::string error;
    shard->mapping = gufo::platform::ReadOnlyMappedFile::Open(shard->path, &error);
    if (!shard->mapping.valid()) {
      Fail("cannot map " + shard->path.string() + ": " + error);
    }
    try {
      shard->header = st::Parse(std::as_bytes(
          std::span(shard->mapping.data(), shard->mapping.size())));
    } catch (const st::Error& parse_error) {
      Fail(shard->path.string() + ": " + parse_error.what());
    }
    if (shard->header.payload_offset > shard->mapping.size()) {
      Fail(shard->path.string() + ": header runs past the end of the file");
    }
    shards_.push_back(std::move(shard));
  }
  std::size_t total = 0;
  for (const auto& shard : shards_) {
    total += shard->header.tensors.size();
  }
  tensors_.reserve(total);
  for (std::uint32_t index = 0; index < shards_.size(); ++index) {
    const auto& shard = *shards_[index];
    for (const auto& tensor : shard.header.tensors) {
      CheckExtent(shard.header, tensor, shard.mapping.size(), shard.path);
      SafetensorsTensor view;
      view.name = tensor.name;
      view.dtype = tensor.dtype;
      view.shape = tensor.shape;
      view.shard = index;
      view.file_offset = shard.header.payload_offset + tensor.begin;
      view.bytes = std::as_bytes(std::span(
          shard.mapping.data() + view.file_offset,
          static_cast<std::size_t>(tensor.end - tensor.begin)));
      if (!by_name_.emplace(view.name, tensors_.size()).second) {
        Fail("tensor " + tensor.name + " appears in more than one place (" +
             shard.path.filename().string() + ")");
      }
      tensors_.push_back(view);
    }
  }
}

SafetensorsFiles SafetensorsFiles::FromIndex(std::filesystem::path directory,
                                             std::string_view index_name) {
  const auto index_path = directory / std::string(index_name);
  // The release index is 108-254 kB; 16 MiB is far above any real one.
  const auto index = ReadJsonFile(index_path, std::size_t{16} << 20U);
  const auto* weights = index.find("weight_map");
  if (weights == nullptr || !weights->is_object() || weights->empty()) {
    Fail(index_path.string() + " has no weight_map object");
  }
  std::vector<std::string> files;
  std::set<std::string> distinct;
  for (const auto& [name, value] : weights->members()) {
    if (!value.is_string()) {
      Fail(index_path.string() + ": the shard of " + name + " is not a string");
    }
    CheckFileName(value.str());
    if (distinct.insert(value.str()).second) {
      files.push_back(value.str());
    }
  }
  std::sort(files.begin(), files.end());
  SafetensorsFiles result(std::move(directory), std::move(files));
  if (weights->size() != result.tensors_.size()) {
    Fail(index_path.string() + " names " + std::to_string(weights->size()) +
         " tensors but the shards hold " + std::to_string(result.tensors_.size()));
  }
  for (const auto& [name, value] : weights->members()) {
    const auto* tensor = result.Find(name);
    if (tensor == nullptr ||
        result.shards_[tensor->shard]->path.filename() != value.str()) {
      Fail(index_path.string() + " places " + name + " in " + value.str() +
           ", which does not hold it");
    }
  }
  return result;
}

SafetensorsFiles::SafetensorsFiles(SafetensorsFiles&&) noexcept = default;
SafetensorsFiles& SafetensorsFiles::operator=(SafetensorsFiles&&) noexcept = default;
SafetensorsFiles::~SafetensorsFiles() = default;

const SafetensorsTensor* SafetensorsFiles::Find(std::string_view name) const noexcept {
  const auto found = by_name_.find(name);
  return found == by_name_.end() ? nullptr : &tensors_[found->second];
}

const SafetensorsTensor& SafetensorsFiles::Require(std::string_view name) const {
  const auto* tensor = Find(name);
  if (tensor == nullptr) {
    Fail("missing tensor " + std::string(name) + " in " + directory_.string());
  }
  return *tensor;
}

const SafetensorsTensor& SafetensorsFiles::Require(
    std::string_view name, st::Dtype dtype,
    std::initializer_list<std::uint64_t> shape) const {
  const auto& tensor = Require(name);
  if (tensor.dtype != dtype ||
      !std::equal(tensor.shape.begin(), tensor.shape.end(), shape.begin(), shape.end())) {
    std::string expected(st::Name(dtype));
    expected += '[';
    bool first = true;
    for (const auto dimension : shape) {
      expected += first ? "" : ", ";
      expected += std::to_string(dimension);
      first = false;
    }
    expected += ']';
    Fail("tensor " + std::string(name) + " is " + tensor.Describe() + ", expected " +
         expected);
  }
  return tensor;
}

std::size_t SafetensorsFiles::ShardCount() const noexcept { return shards_.size(); }

SafetensorsFiles::Shard SafetensorsFiles::ShardAt(std::size_t index) const {
  const auto& shard = *shards_.at(index);
  return {shard.path, shard.mapping.data(), shard.mapping.size(),
          shard.mapping.PlatformHandle()};
}

std::span<const std::pair<std::string, std::string>> SafetensorsFiles::Metadata(
    std::size_t shard) const {
  return shards_.at(shard)->header.metadata;
}

std::vector<gufo::core::GgufMappedRegion> SafetensorsFiles::MappedRegions() const {
  std::vector<gufo::core::GgufMappedRegion> regions;
  regions.reserve(shards_.size());
  for (const auto& shard : shards_) {
    gufo::core::GgufMappedRegion region;
    region.data = shard->mapping.data();
    region.size = shard->mapping.size();
    region.file_descriptor = shard->mapping.PlatformHandle();
    region.source_path = shard->path;
    regions.push_back(std::move(region));
  }
  return regions;
}

}  // namespace reax::common
