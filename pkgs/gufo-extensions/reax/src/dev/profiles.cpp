// SPDX-License-Identifier: MIT
#include "dev/profiles.hpp"

#include <stdexcept>
#include <system_error>

#include "profile.hpp"
#include "release_layout.hpp"  // kReleaseRevision

namespace reax::dev {
namespace {
const Value& Field(const Value& object, const char* name) {
  const auto* value = object.find(name);
  if (!value) throw std::invalid_argument(std::string("missing profile field: ") + name);
  return *value;
}
std::string String(const Value& object, const char* name) {
  const auto& value = Field(object, name);
  if (!value.is_string() || value.str().empty())
    throw std::invalid_argument(std::string("profile field must be a nonempty string: ") + name);
  return value.str();
}
std::filesystem::path File(const Value& object, const char* name,
                            const std::filesystem::path& parent) {
  std::filesystem::path path = String(object, name);
  if (path.is_relative()) path = parent / path;
  path = path.lexically_normal();
  std::error_code error;
  if (!std::filesystem::is_regular_file(path, error))
    throw std::invalid_argument("missing local model artifact: " + path.string());
  return path;
}
// A member's weights: a GGUF file or an official part directory.
std::filesystem::path Weights(const Value& object, const std::filesystem::path& parent) {
  std::filesystem::path path = String(object, "weights");
  if (path.is_relative()) path = parent / path;
  path = path.lexically_normal();
  std::error_code error;
  if (std::filesystem::is_directory(path, error)) {
    if (!std::filesystem::is_regular_file(path / "decision_config.json", error))
      throw std::invalid_argument("not an official REAX part directory: " + path.string());
    return path;
  }
  return File(object, "weights", parent);
}
PartArtifact Part(const Value& parts, const char* name,
                    const std::filesystem::path& parent, bool gemma) {
  const auto& value = Field(parts, name);
  if (!value.is_object() || value.size() != (gemma ? 2 : 1))
    throw std::invalid_argument(std::string("profile part needs weights") +
                                (gemma ? " and decision_config: " : ": ") + name);
  PartArtifact out{Weights(value, parent), {}};
  if (gemma) out.decision_config = File(value, "decision_config", parent);
  return out;
}
}  // namespace

std::string_view PrecisionName(Precision precision) {
  switch (precision) {
    case Precision::kReference16: return "sequential-16bit-reference";
    case Precision::kD3Q8Candidate: return "sequential-d3-q8_0-candidate";
    case Precision::kUDQ8Candidate: return "sequential-ud-q8_0-candidate";
  }
  throw std::invalid_argument("unknown native REAX precision policy");
}
std::string EnsembleModelId(Precision precision) {
  return precision == Precision::kReference16
      ? "reax14-native-reference"
      : precision == Precision::kD3Q8Candidate
          ? "reax14-native-d3-q8-candidate" : "reax14-native-ud-q8-candidate";
}
std::string EnsembleArithmetic(Precision precision) {
  return precision == Precision::kReference16
      ? "U/D BF16 stored weights and FP16 intermediates; Karpo NVFP4-dequantized W4A16; FP32 readouts"
      : precision == Precision::kD3Q8Candidate
          ? "U BF16 and Karpo NVFP4-dequantized W4A16 with FP16 intermediates; D3 Q8_0 selected matrices with FP16 inputs, BF16 embedding/GDN alpha/beta/output; FP32 controls/readouts"
          : "U/D selected Q8_0 weights with donor execution arithmetic; BF16 embeddings and D3 GDN alpha/beta/output; Karpo NVFP4-dequantized W4A16; FP32 controls/readouts";
}

bool ComponentUsesQ8(std::string_view part, Precision precision) {
  if (part == "karpo") {
    if (precision == Precision::kReference16) return false;
    throw std::invalid_argument("Karpo has no Q8 artifact policy; use the reference precision");
  }
  if (part == "utopia") {
    if (precision == Precision::kD3Q8Candidate)
      throw std::invalid_argument("the D3 Q8 policy keeps Utopia at the reference; use the reference precision");
    return precision == Precision::kUDQ8Candidate;
  }
  if (part == "d3u") return precision != Precision::kReference16;
  throw std::invalid_argument("REAX 1.4 component must be utopia, karpo or d3u");
}

NativeProfile ReadProfile(const std::filesystem::path& path) {
  const auto value = ReadJsonFile(path);
  if (!value.is_object() || String(value, "release_revision") != kReleaseRevision)
    throw std::invalid_argument("not the pinned REAX 1.4 native profile");
  const auto schema = String(value, "schema");
  const bool component = schema == kComponentProfileSchema;
  if (!component && schema != kProfileSchema)
    throw std::invalid_argument("not the pinned REAX 1.4 native profile");
  bool resident = false;
  if (const auto* flag = value.find("resident")) {
    if (!flag->is_bool() || component)
      throw std::invalid_argument("profile field resident must be a boolean of an ensemble profile");
    resident = flag->as_bool();
  }
  const auto& parts = Field(value, "parts");
  if (component && (!parts.is_object() || parts.size() != 1))
    throw std::invalid_argument("a REAX 1.4 component profile names exactly one of utopia, karpo and d3u");
  if (!component && (!parts.is_object() || parts.size() != 3))
    throw std::invalid_argument("REAX 1.4 needs exactly utopia, karpo and d3u");
  NativeProfile out;
  const auto precision = String(value, "precision");
  if (precision == PrecisionName(Precision::kReference16))
    out.precision = Precision::kReference16;
  else if (precision == PrecisionName(Precision::kD3Q8Candidate))
    out.precision = Precision::kD3Q8Candidate;
  else if (precision == PrecisionName(Precision::kUDQ8Candidate))
    out.precision = Precision::kUDQ8Candidate;
  else
    throw std::invalid_argument("not a pinned REAX 1.4 native precision policy");
  out.path = std::filesystem::absolute(path).lexically_normal();
  const auto parent = out.path.parent_path();
  if (component) {
    out.component = parts.members().front().first;
    (void)ComponentUsesQ8(out.component, out.precision);
    const bool gemma = out.component != "d3u";
    auto& part = out.component == "utopia" ? out.utopia
               : out.component == "karpo"  ? out.karpo : out.d3u;
    part = Part(parts, out.component.c_str(), parent, gemma);
    return out;
  }
  out.resident = resident;
  out.utopia = Part(parts, "utopia", parent, true);
  out.karpo = Part(parts, "karpo", parent, true);
  out.d3u = Part(parts, "d3u", parent, false);
  if (out.utopia.weights == out.karpo.weights || out.utopia.weights == out.d3u.weights ||
      out.karpo.weights == out.d3u.weights)
    throw std::invalid_argument("REAX members need three distinct checkpoint paths");
  return out;
}

bool ProbeProfile(std::string_view path) {
  try {
    const auto value = ReadJsonFile(std::filesystem::path(path));
    if (!value.is_object()) return false;
    const auto schema = value.member_str("schema");
    return schema == kProfileSchema || schema == kComponentProfileSchema;
  } catch (const std::exception&) {
    return false;
  }
}
bool ResolveProfile(std::string_view path, std::string* error) {
  try {
    (void)ReadProfile(std::filesystem::path(path));
    return true;
  } catch (const std::exception& exception) {
    if (error) *error = exception.what();
    return false;
  }
}

}  // namespace reax::dev
