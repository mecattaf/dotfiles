// SPDX-License-Identifier: MIT
#include "profile.hpp"

#include <fstream>
#include <stdexcept>

namespace reax {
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
PartArtifact Part(const Value& parts, const char* name,
                    const std::filesystem::path& parent, bool gemma) {
  const auto& value = Field(parts, name);
  if (!value.is_object() || value.size() != (gemma ? 2 : 1))
    throw std::invalid_argument(std::string("profile part needs weights") +
                                (gemma ? " and decision_config: " : ": ") + name);
  PartArtifact out{File(value, "weights", parent), {}};
  if (gemma) out.decision_config = File(value, "decision_config", parent);
  return out;
}
}  // namespace

Value ReadJsonFile(const std::filesystem::path& path) {
  // Profiles and decision configuration are small metadata. Never read a
  // checkpoint's weight bytes while probing the decision provider.
  constexpr std::uintmax_t maximum = 1024 * 1024;
  std::error_code error;
  const auto size = std::filesystem::file_size(path, error);
  if (error || size > maximum)
    throw std::invalid_argument("unreadable or oversized JSON metadata: " + path.string());
  std::ifstream input(path, std::ios::binary);
  if (!input) throw std::invalid_argument("cannot open JSON metadata: " + path.string());
  std::string text(static_cast<std::size_t>(size), '\0');
  input.read(text.data(), static_cast<std::streamsize>(text.size()));
  if (input.gcount() != static_cast<std::streamsize>(text.size()))
    throw std::invalid_argument("JSON metadata changed while reading: " + path.string());
  return gufo::json::parse(text);
}

NativeProfile ReadProfile(const std::filesystem::path& path) {
  const auto value = ReadJsonFile(path);
  if (!value.is_object() || String(value, "schema") != kProfileSchema ||
      String(value, "release_revision") != kReleaseRevision)
    throw std::invalid_argument("not the pinned REAX 1.4 native profile");
  const auto& parts = Field(value, "parts");
  if (!parts.is_object() || parts.size() != 3)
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
    return value.is_object() && value.member_str("schema") == kProfileSchema;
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
}  // namespace reax
