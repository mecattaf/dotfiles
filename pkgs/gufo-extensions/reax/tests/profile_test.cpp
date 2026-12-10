// SPDX-License-Identifier: MIT
#include "profile.hpp"

#include <array>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <stdexcept>

namespace {
struct Scratch {
  std::filesystem::path path;
  Scratch() {
    std::array<char, 40> pattern{};
    const std::string name = "/tmp/reax-profile-test-XXXXXX";
    std::copy(name.begin(), name.end(), pattern.begin());
    const auto* made = mkdtemp(pattern.data());
    if (!made) throw std::runtime_error("cannot create profile test directory");
    path = made;
  }
  ~Scratch() { std::error_code error; std::filesystem::remove_all(path, error); }
};
void Check(bool ok) { if (!ok) throw std::runtime_error("profile assertion failed"); }
reax::Value Good() {
  return gufo::json::parse(R"({
    "schema":"reax14-native-reference-v1",
    "release_revision":"5fe7ccea482bc7d63c65296eae1df5763ce04564",
    "precision":"sequential-16bit-reference",
    "parts":{
      "utopia":{"weights":"u.gguf","decision_config":"decision.json"},
      "karpo":{"weights":"k.gguf","decision_config":"decision.json"},
      "d3u":{"weights":"d.gguf"}
    }})");
}
void Save(const std::filesystem::path& path, const reax::Value& value) {
  std::ofstream(path, std::ios::binary) << value.dump();
}
}  // namespace

int main() {
  Scratch scratch;
  const auto profile = scratch.path / "profile.json";
  // These are parser-only fixtures, never model artifacts or GPU inputs.
  for (const auto* name : {"u.gguf", "k.gguf", "d.gguf", "decision.json"})
    std::ofstream(scratch.path / name).put('\0');
  Save(profile, Good());
  Check(reax::ProbeProfile(profile.string()));
  const auto parsed = reax::ReadProfile(profile);
  Check(parsed.utopia.weights == scratch.path / "u.gguf");
  Check(parsed.karpo.decision_config == scratch.path / "decision.json");
  Check(parsed.d3u.weights == scratch.path / "d.gguf");
  Check(parsed.precision == reax::Precision::kReference16);
  auto candidate = Good();
  candidate["precision"] = "sequential-d3-q8_0-candidate";
  Save(profile, candidate);
  Check(reax::ReadProfile(profile).precision == reax::Precision::kD3Q8Candidate);
  candidate["precision"] = "sequential-ud-q8_0-candidate";
  Save(profile, candidate);
  Check(reax::ReadProfile(profile).precision == reax::Precision::kUDQ8Candidate);
  Check(!reax::ProbeProfile((scratch.path / "d.gguf").string()));
  std::string error;
  auto wrong = Good();
  wrong["release_revision"] = "moving-main";
  Save(profile, wrong);
  Check(!reax::ResolveProfile(profile.string(), &error));
  Check(error.find("pinned REAX") != std::string::npos);
  wrong = Good(); wrong["precision"] = "unverified-fp8"; Save(profile, wrong);
  Check(!reax::ResolveProfile(profile.string(), &error));
  wrong = Good(); wrong["parts"]["karpo"]["weights"] = "u.gguf"; Save(profile, wrong);
  Check(!reax::ResolveProfile(profile.string(), &error));
  Check(error.find("distinct") != std::string::npos);
  wrong = Good(); wrong["parts"]["utopia"]["decision_config"] = "missing.json";
  Save(profile, wrong);
  Check(reax::ProbeProfile(profile.string()));
  Check(!reax::ResolveProfile(profile.string(), &error));
  Check(error.find("missing local model artifact") != std::string::npos);
  wrong = Good(); wrong["parts"]["extra"] = reax::Value::object(); Save(profile, wrong);
  Check(!reax::ResolveProfile(profile.string(), &error));
  Save(profile, Good());
  std::filesystem::resize_file(profile, 1024 * 1024 + 1);
  Check(!reax::ProbeProfile(profile.string()));
  std::cout << "REAX profile checks passed without opening model weight data\n";
}
