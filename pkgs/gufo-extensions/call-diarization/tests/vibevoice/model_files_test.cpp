#include "../../src/vibevoice/model_files.hpp"

#include <cassert>
#include <cstdlib>
#include <fstream>
#include <stdexcept>

namespace v = gufo::models::vibevoice;
int main() {
  char pattern[] = "/tmp/vibevoice-model-files-XXXXXX";
  const auto* name = ::mkdtemp(pattern);
  assert(name);
  const auto directory = std::filesystem::path(name);
  struct Cleanup {
    std::filesystem::path path;
    ~Cleanup() { std::filesystem::remove_all(path); }
  } cleanup{directory};
  {
    std::ofstream config(directory / "config.json");
    config << "{\"model_type\":\"streaming-fixture\"}";
  }
  // A real minimal BF16 safetensors file, not a mock Find implementation.
  std::string header =
      "{\"old.weight\":{\"dtype\":\"BF16\",\"shape\":[1],\"data_offsets\":[0,2]"
      "}}";
  while (header.size() % 8)
    header += ' ';
  {
    std::ofstream file(directory / "model.safetensors", std::ios::binary);
    const std::uint64_t size = header.size();
    for (int i = 0; i < 8; ++i)
      file.put(static_cast<char>(size >> (i * 8)));
    file << header;
    file.put('\x80');
    file.put('\x3f');
  }
  bool validated = false;
  v::ModelFiles files(
      directory,
      [&](const gufo::json::Value& config) {
        assert(config.member_str("model_type") == "streaming-fixture");
        validated = true;
      },
      [](std::string_view key) {
        return key == "canonical.weight" ? "old.weight" : std::string(key);
      });
  assert(validated &&
         !std::filesystem::exists(directory / "generation_config.json"));
  assert(files.Contains("canonical.weight"));
  const auto tensor = files.Find("canonical.weight");
  assert(tensor.shape == std::vector<std::uint64_t>{1});
  assert(tensor.dtype == gufo::safetensors::Dtype::kBF16);
  assert(tensor.bytes.size() == 2);
  assert(tensor.bytes[0] == std::byte{0x80} &&
         tensor.bytes[1] == std::byte{0x3f});
  bool rejected = false;
  try {
    v::ModelFiles offline(directory);
  } catch (const std::exception&) {
    rejected = true;
  }
  assert(rejected);
  rejected = false;
  try {
    v::ModelFiles missing_validator(directory, {}, {});
  } catch (const std::invalid_argument&) {
    rejected = true;
  }
  assert(rejected);
}
