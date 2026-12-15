// SPDX-License-Identifier: MIT
#include "profile.hpp"

#include <fstream>
#include <stdexcept>
#include <string>
#include <system_error>

namespace reax {
Value ReadJsonFile(const std::filesystem::path& path) {
  // Probing reads metadata only; never a checkpoint's weight bytes.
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
}  // namespace reax
