// SPDX-License-Identifier: MIT
#pragma once
#include <cstddef>
namespace reax {
// Device memory for one pass. Take() returns 2 MiB-aligned device memory that stays
// valid until the owner's next Reset(); it throws std::runtime_error when the pass
// does not fit.
struct PassAllocator {
  virtual ~PassAllocator() = default;
  virtual void* Take(std::size_t bytes) = 0;
};
}  // namespace reax
