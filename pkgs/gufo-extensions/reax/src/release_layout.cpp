// SPDX-License-Identifier: MIT
#include "release_layout.hpp"

#include <stdexcept>
#include <system_error>

#include "profile.hpp"

namespace reax {
namespace {
// UPSTREAMS.json at kReleaseRevision, entry by entry.
struct Upstream {
  std::string_view repo;
  std::string_view revision;
  std::string_view copied_to;  // empty: a lineage entry with no part directory
};
constexpr std::array<Upstream, 5> kUpstreams{{
    {"utopia-lab/utopia-r2-v1", "ee021e6472e50e85412aa49f0a4f393f0533a470", "part-utopia"},
    {"machinez/karpo-decision-31B-NVFP4", "2ab6b034047b35834d8e8b586479062a72b5e9a1",
     "part-karpo"},
    {"MachinePulseAI/karpo-decision-31B", "b8e6fd7463cea8662c556d6257955d7ef9c10d19", ""},
    {"vllm-sr/d3-ultra", "3ac9ff15579ca9193a0d44f4fa9056f2ea62731d", "part-d3u"},
    {"google/gemma-4-31B-it", "842da3794eaa0b77d5f08bae87a17459d91ff475", ""},
}};

void Require(bool ok, const std::string& what) {
  if (!ok)
    throw std::invalid_argument("not the REAX 1.4 release at " +
                                std::string(kReleaseRevision) + ": " + what);
}
bool Text(const Value& object, const char* field, std::string_view expected) {
  const auto* value = object.find(field);
  return value && value->is_string() && value->str() == expected;
}
bool Number(const Value& object, const char* field, double expected) {
  const auto* value = object.find(field);
  return value && value->is_number() && value->as_double() == expected;
}
bool Codes(const Value& config) {
  const auto* codes = config.find("codes");
  const auto* ids = config.find("token_ids");
  return codes && codes->is_array() && codes->size() == 255 && ids && ids->is_array() &&
         ids->size() == 255;
}

void CheckUpstreams(const std::filesystem::path& file) {
  const auto upstreams = ReadJsonFile(file);
  Require(upstreams.is_array() && upstreams.size() == kUpstreams.size(),
          "UPSTREAMS.json must list the five pinned upstreams");
  std::size_t index = 0;
  for (const auto& entry : upstreams.items()) {
    const auto& expected = kUpstreams[index++];
    const std::size_t fields = expected.copied_to.empty() ? 3 : 4;
    Require(entry.is_object() && entry.size() == fields && Text(entry, "repo", expected.repo) &&
                Text(entry, "revision", expected.revision) &&
                Text(entry, "license", "apache-2.0") &&
                (expected.copied_to.empty() || Text(entry, "copied_to", expected.copied_to)),
            "UPSTREAMS.json entry " + std::to_string(index) + " is not " +
                std::string(expected.repo) + "@" + std::string(expected.revision));
  }
}
void CheckGemmaConfig(const std::filesystem::path& file) {
  const auto config = ReadJsonFile(file);
  Require(config.is_object() && Text(config, "template", "karpo-blocks-v1") &&
              Number(config, "format_version", 1) &&
              Text(config, "base_model", "google/gemma-4-31B-it") &&
              Text(config, "readout_dtype", "float32") && Codes(config),
          file.string() + " is not a REAX 1.4 Gemma decision configuration");
}
void CheckD3Config(const std::filesystem::path& file) {
  const auto config = ReadJsonFile(file);
  Require(config.is_object() && Text(config, "format_id", "d3-code-readout-v1") &&
              Number(config, "format_version", 1) &&
              Text(config, "readout_dtype", "float32") && Codes(config),
          file.string() + " is not the REAX 1.4 D3 decision configuration");
}
}  // namespace

ReleaseLayout ReadRelease(const std::filesystem::path& model_root) {
  std::error_code error;
  Require(!model_root.empty() && std::filesystem::is_directory(model_root, error),
          "the model root must be the release directory");
  ReleaseLayout out;
  out.root = std::filesystem::absolute(model_root, error).lexically_normal();
  Require(!error, "cannot resolve the model root");
  out.utopia = out.root / "part-utopia";
  out.karpo = out.root / "part-karpo";
  out.d3u = out.root / "part-d3u";
  for (const auto* part : {&out.utopia, &out.karpo, &out.d3u})
    Require(std::filesystem::is_directory(*part, error),
            "missing part directory " + part->filename().string());
  // Sizes first: a stat per file, before any metadata is parsed.
  for (const auto& identity : kReleaseIdentity) {
    const auto size = std::filesystem::file_size(out.root / identity.path, error);
    Require(!error && size == identity.bytes,
            std::string(identity.path) + " must have " + std::to_string(identity.bytes) +
                " bytes");
  }
  CheckUpstreams(out.root / "UPSTREAMS.json");
  CheckGemmaConfig(out.utopia / "decision_config.json");
  CheckGemmaConfig(out.karpo / "decision_config.json");
  CheckD3Config(out.d3u / "decision_config.json");
  out.revision = std::string(kReleaseRevision);
  return out;
}

std::optional<ReleaseLayout> ProbeRelease(const std::filesystem::path& model_root) {
  try {
    return ReadRelease(model_root);
  } catch (const std::exception&) {
    return std::nullopt;
  }
}

bool ProbeReleaseRoot(std::string_view model_root) {
  return ProbeRelease(std::filesystem::path(model_root)).has_value();
}

void VerifyReleaseIdentity(
    const ReleaseLayout& layout,
    const std::function<std::string(const std::filesystem::path&)>& sha256_file) {
  if (!sha256_file) throw std::invalid_argument("REAX release check needs a SHA-256 reader");
  for (const auto& identity : kReleaseIdentity)
    Require(sha256_file(layout.root / identity.path) == identity.sha256,
            std::string(identity.path) + " differs from the pinned file (SHA-256)");
}
}  // namespace reax
