// SPDX-License-Identifier: MIT
// The release route's metadata: JSON metadata limits and the identification
// of the official REAX 1.4 snapshot. Fixtures are small parser inputs, never
// model artifacts. An optional argument names a real release directory, which
// must then be identified as well.
#include "profile.hpp"
#include "release_defaults.hpp"
#include "release_layout.hpp"

#include <stdlib.h>

#include <array>
#include <fstream>
#include <functional>
#include <iostream>
#include <stdexcept>
#include <string>

namespace {
struct Scratch {
  std::filesystem::path path;
  Scratch() {
    auto pattern = (std::filesystem::temp_directory_path() / "reax-release-test-XXXXXX").string();
    const auto* made = mkdtemp(pattern.data());
    if (!made) throw std::runtime_error("cannot create release test directory");
    path = made;
  }
  ~Scratch() { std::error_code error; std::filesystem::remove_all(path, error); }
};
void Check(bool ok, const char* what = "release metadata assertion failed") {
  if (!ok) throw std::runtime_error(what);
}
void Write(const std::filesystem::path& path, const std::string& text) {
  std::filesystem::create_directories(path.parent_path());
  std::ofstream(path, std::ios::binary) << text;
}
// JSON padded with whitespace to the pinned size of the identity file.
std::string Padded(std::string json, std::uint64_t bytes) {
  if (json.size() > bytes) throw std::logic_error("fixture longer than the pinned file");
  json.append(bytes - json.size(), ' ');
  return json;
}
std::uint64_t Pinned(std::string_view path) {
  for (const auto& file : reax::kReleaseIdentity)
    if (file.path == path) return file.bytes;
  throw std::logic_error("not an identity file");
}
std::string Codes() {
  std::string codes = "\"codes\":[", ids = "\"token_ids\":[";
  for (int i = 0; i < 255; ++i) {
    codes += (i ? ",\"" : "\"") + std::to_string(i) + "\"";
    ids += (i ? "," : "") + std::to_string(1000 + i);
  }
  return codes + "]," + ids + "]";
}
std::string Upstreams(const std::string& utopia_revision = "ee021e6472e50e85412aa49f0a4f393f0533a470") {
  return Padded(
      R"([{"repo":"utopia-lab/utopia-r2-v1","revision":")" + utopia_revision +
          R"(","license":"apache-2.0","copied_to":"part-utopia"},)"
          R"({"repo":"machinez/karpo-decision-31B-NVFP4","revision":"2ab6b034047b35834d8e8b586479062a72b5e9a1","license":"apache-2.0","copied_to":"part-karpo"},)"
          R"({"repo":"MachinePulseAI/karpo-decision-31B","revision":"b8e6fd7463cea8662c556d6257955d7ef9c10d19","license":"apache-2.0"},)"
          R"({"repo":"vllm-sr/d3-ultra","revision":"3ac9ff15579ca9193a0d44f4fa9056f2ea62731d","license":"apache-2.0","copied_to":"part-d3u"},)"
          R"({"repo":"google/gemma-4-31B-it","revision":"842da3794eaa0b77d5f08bae87a17459d91ff475","license":"apache-2.0"}])",
      Pinned("UPSTREAMS.json"));
}
std::string GemmaConfig(std::string_view part, const std::string& template_name = "karpo-blocks-v1") {
  return Padded(R"({"template":")" + template_name +
                    R"(","format_version":1,"base_model":"google/gemma-4-31B-it","readout_dtype":"float32",)" +
                    Codes() + "}",
                Pinned(std::string("part-") + std::string(part) + "/decision_config.json"));
}
std::string D3Config(const std::string& format = "d3-code-readout-v1") {
  return Padded(R"({"format_version":1,"format_id":")" + format +
                    R"(","readout_dtype":"float32",)" + Codes() + "}",
                Pinned("part-d3u/decision_config.json"));
}
void Release(const std::filesystem::path& root) {
  Write(root / "UPSTREAMS.json", Upstreams());
  Write(root / "part-utopia/decision_config.json", GemmaConfig("utopia"));
  Write(root / "part-karpo/decision_config.json", GemmaConfig("karpo"));
  Write(root / "part-d3u/decision_config.json", D3Config());
}
bool Refused(const std::filesystem::path& root, const char* needle) {
  try {
    (void)reax::ReadRelease(root);
  } catch (const std::invalid_argument& error) {
    return std::string(error.what()).find(needle) != std::string::npos;
  }
  return false;
}
}  // namespace

int main(int argc, char** argv) {
  Scratch scratch;
  // JSON metadata is read whole only up to 1 MiB.
  const auto small = scratch.path / "small.json";
  Write(small, R"({"a":1})");
  Check(reax::ReadJsonFile(small).member_double("a") == 1);
  std::filesystem::resize_file(small, 1024 * 1024 + 1);
  bool refused = false;
  try { (void)reax::ReadJsonFile(small); } catch (const std::invalid_argument&) { refused = true; }
  Check(refused, "oversized metadata must be refused");
  refused = false;
  try { (void)reax::ReadJsonFile(scratch.path / "missing.json"); } catch (const std::invalid_argument&) { refused = true; }
  Check(refused, "missing metadata must be refused");

  // The release snapshot is identified from its metadata alone.
  const auto root = scratch.path / "REAX-1.4";
  Release(root);
  const auto layout = reax::ProbeRelease(root);
  Check(layout.has_value(), "the pinned layout must be identified");
  Check(layout->root == std::filesystem::absolute(root).lexically_normal());
  Check(layout->utopia == layout->root / "part-utopia" && layout->karpo == layout->root / "part-karpo" &&
        layout->d3u == layout->root / "part-d3u");
  Check(layout->revision == "5fe7ccea482bc7d63c65296eae1df5763ce04564");
  Check(reax::ProbeReleaseRoot(root.string()));
  Check(!reax::ProbeReleaseRoot((root / "UPSTREAMS.json").string()), "a file is not the release");
  Check(!reax::ProbeReleaseRoot((scratch.path / "absent").string()));

  // Identity: SHA-256 of the identity files, read through the given hasher.
  auto pinned = [](const std::filesystem::path& file) {
    for (const auto& identity : reax::kReleaseIdentity)
      if (file.string().ends_with(identity.path)) return std::string(identity.sha256);
    return std::string();
  };
  reax::VerifyReleaseIdentity(*layout, pinned);
  refused = false;
  try {
    reax::VerifyReleaseIdentity(*layout, [&](const std::filesystem::path& file) {
      return file.filename() == "UPSTREAMS.json" ? std::string(64, '0') : pinned(file);
    });
  } catch (const std::invalid_argument& error) {
    refused = std::string(error.what()).find("UPSTREAMS.json differs") != std::string::npos;
  }
  Check(refused, "a changed identity file must be refused");

  // Anything else is not this release, with the reason named.
  Write(root / "UPSTREAMS.json", Upstreams("0000000000000000000000000000000000000000"));
  Check(Refused(root, "UPSTREAMS.json entry 1"), "another Utopia revision");
  Check(!reax::ProbeRelease(root).has_value());
  Write(root / "UPSTREAMS.json", R"([])");
  Check(Refused(root, "UPSTREAMS.json must have 694 bytes"), "identity sizes");
  Release(root);
  Write(root / "part-d3u/decision_config.json", D3Config("d3-code-readout-v2"));
  Check(Refused(root, "D3 decision configuration"), "another D3 format");
  Release(root);
  Write(root / "part-karpo/decision_config.json", GemmaConfig("karpo", "karpo-blocks-v2"));
  Check(Refused(root, "Gemma decision configuration"), "another Gemma template");
  Release(root);
  std::filesystem::remove_all(root / "part-d3u");
  Check(Refused(root, "missing part directory part-d3u"), "missing part");
  Release(root);
  Check(reax::ProbeRelease(root).has_value());

  // The shipped defaults (release_defaults.hpp).
  Check(reax::kKarpoActivations == reax::KarpoActivations::kA16);
  Check(!reax::kGemmaPrefixReuse);
  Check(reax::KarpoActivationsName(reax::kKarpoActivations) == "a16");
  Check(reax::kReleasePrecision == "resident-ud-q8_0-karpo-nvfp4-w4a16");
  Check(!reax::kReleaseQualified);
  Check(reax::kReleaseModelId == "reax-1.4" && reax::kReleaseKey == "manifest:reax-1.4");

  if (argc > 1) {
    const auto real = reax::ReadRelease(argv[1]);
    std::cout << "identified the REAX 1.4 release at " << real.root.string() << '\n';
  }
  std::cout << "REAX release metadata checks passed without opening model weight data\n";
}
