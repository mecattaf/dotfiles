// SPDX-License-Identifier: MIT
#pragma once

#include <filesystem>

#include "core.hpp"

namespace reax {
// Small JSON metadata (decision configurations, UPSTREAMS.json): at most
// 1 MiB, read whole. Never used for weight bytes. Throws
// std::invalid_argument when the file is missing, oversized or unreadable.
Value ReadJsonFile(const std::filesystem::path& path);
}  // namespace reax
