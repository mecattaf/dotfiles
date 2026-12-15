// SPDX-License-Identifier: MIT
#pragma once

#include <gufo/ext/json.hpp>

#include <cstddef>
#include <cstdint>
#include <memory>

#include "pass_allocator.hpp"

namespace reax {
// The pass memory the three resident members share. Members run one after
// another, so one region sized for the request's largest pass serves all of
// them: the runner maps it before the first member (Begin), rewinds it after
// every member (Reset) and returns its pages after the request (End), so an
// idle runner holds weights only.
//
// Every Take is 2 MiB-aligned and consumes its size rounded up to
// kAlignment. A member's PassBytes(plan) counts that rounding (TakeBytes).
// Memory taken is valid until the next Reset: a member takes its pass memory
// again on every Run and keeps no pointer into it between requests.
class PassArena : public PassAllocator {
public:
  static constexpr std::size_t kAlignment = std::size_t{2} << 20;
  // What one Take of `bytes` consumes.
  [[nodiscard]] static constexpr std::uint64_t TakeBytes(std::uint64_t bytes) {
    return (bytes + kAlignment - 1) / kAlignment * kAlignment;
  }

  // Maps memory for passes of up to `bytes` (rounded up to kAlignment).
  // Throws std::runtime_error when the memory cannot be mapped. Takes beyond
  // `bytes` throw std::runtime_error.
  virtual void Begin(std::uint64_t bytes) = 0;
  // Waits for all device work queued so far, then rewinds: the next Take
  // starts at the beginning again and earlier Takes are no longer valid.
  virtual void Reset() = 0;
  // After the request, also after a failure: waits for the device, then
  // returns the mapped pages. Idempotent.
  virtual void End() noexcept = 0;
  // {"kind", "mapped_bytes", "peak_bytes", "requests", ...} for provenance.
  [[nodiscard]] virtual gufo::json::Value Describe() const = 0;
};

// The live memory a load or a request may count on.
struct LiveMemory {
  // What admission compares with.
  std::uint64_t free_bytes = 0;
  // The readings behind free_bytes, reported in provenance.
  gufo::json::Value detail;
};

// HIP implementations (src/pass_arena.cpp, the module's HIP target).
// The arena uses Gufo's ScratchArena (address space reserved per size, pages
// mapped for a request and returned to the driver after it) and falls back to
// one device slab grown between requests where device memory is not
// demand-mapped. Describe()["kind"] says which one runs.
std::unique_ptr<PassArena> CreateDevicePassArena();
// Gufo's admission query (free device memory less the state promised to
// sessions) and, because this GPU's memory is host RAM, the host memory
// available: free_bytes is the smaller of the two.
LiveMemory QueryLiveMemory();
}  // namespace reax
