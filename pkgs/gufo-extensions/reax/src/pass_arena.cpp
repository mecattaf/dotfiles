// SPDX-License-Identifier: MIT
#include "pass_arena.hpp"

#include <hip/hip_runtime.h>

#include <gufo/ext/experimental/admission_query.hpp>
#include <gufo/ext/experimental/state_memory.hpp>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <stdexcept>
#include <string>

namespace reax {
namespace {
using Clock = std::chrono::steady_clock;
double Milliseconds(Clock::time_point since) {
  return std::chrono::duration<double, std::milli>(Clock::now() - since).count();
}
void Check(hipError_t status, const char* what) {
  if (status == hipSuccess) return;
  (void)hipGetLastError();
  throw std::runtime_error(std::string("REAX pass arena: ") + what + ": " +
                           hipGetErrorString(status));
}

// Gufo's ScratchArena where device memory is demand-mapped: the address space
// is reserved for the request's size (kept while requests keep that size),
// its pages are mapped by Begin and returned to the driver by End. Otherwise
// one hipMalloc slab, grown when a request needs more and kept between
// requests.
class DevicePassArena final : public PassArena {
public:
  ~DevicePassArena() override {
    End();
    scratch_.reset();
    if (slab_) (void)hipFree(slab_);
    (void)hipGetLastError();
  }
  void Begin(std::uint64_t bytes) override {
    if (active_) throw std::logic_error("REAX pass arena: Begin before the last request ended");
    const auto size = TakeBytes(bytes);
    offset_ = 0;
    taken_ = 0;
    size_ = 0;
    map_ms_ = 0;
    release_ms_ = 0;
    const auto start = Clock::now();
    if (size != 0) {
      if (kind_ != Kind::kSlab) MapScratch(size);
      if (kind_ == Kind::kSlab) GrowSlab(size);
    }
    map_ms_ = Milliseconds(start);
    size_ = size;
    active_ = true;
    ++requests_;
  }
  void* Take(std::size_t bytes) override {
    if (!active_) throw std::runtime_error("REAX pass arena: Take outside a request");
    const auto consumed = TakeBytes(bytes);
    if (consumed > size_ - offset_)
      throw std::runtime_error("REAX pass arena: a member took " + std::to_string(offset_ + consumed) +
                               " bytes, more than the " + std::to_string(size_) +
                               " its PassBytes admitted");
    void* pointer = base_ + offset_;
    offset_ += consumed;
    taken_ = std::max(taken_, offset_);
    return pointer;
  }
  void Reset() override {
    Check(hipDeviceSynchronize(), "synchronizing after a member");
    offset_ = 0;
  }
  void End() noexcept override {
    if (!active_) return;
    const auto start = Clock::now();
    (void)hipDeviceSynchronize();
    (void)hipGetLastError();
    // Unmapping waits for in-flight device work as well.
    if (scratch_ && scratch_->transient_mapped()) scratch_->ReleaseTransient();
    release_ms_ = Milliseconds(start);
    active_ = false;
    offset_ = 0;
  }
  gufo::json::Value Describe() const override {
    auto out = gufo::json::Value::object();
    out["kind"] = kind_ == Kind::kScratch ? "scratch-arena"
                  : kind_ == Kind::kSlab  ? "device-slab"
                                          : "unused";
    out["requests"] = requests_;
    // What the last request mapped and took; device memory held while idle.
    out["arena_bytes"] = size_;
    out["taken_bytes"] = taken_;
    out["map_ms"] = map_ms_;
    out["release_ms"] = release_ms_;
    out["idle_bytes"] = kind_ == Kind::kSlab ? slab_bytes_ : std::uint64_t{0};
    return out;
  }

private:
  enum class Kind { kUnused, kScratch, kSlab };
  void MapScratch(std::uint64_t size) {
    std::string error;
    if (!scratch_ || carved_ != size) {
      scratch_.reset();
      base_ = nullptr;
      carved_ = 0;
      scratch_ = gufo::mem::ScratchArena::Reserve(size, &error);
      if (!scratch_) {
        if (!error.empty()) throw std::runtime_error("REAX pass arena: " + error);
        kind_ = Kind::kSlab;  // no demand-mapped device memory here
        return;
      }
      base_ = static_cast<std::uint8_t*>(scratch_->Take(size, 0, &error));
      if (!base_) {
        scratch_.reset();
        throw std::runtime_error("REAX pass arena: " + error);
      }
      carved_ = size;
      kind_ = Kind::kScratch;
    }
    if (!scratch_->MapTransient(&error))
      throw std::runtime_error("REAX pass arena: cannot map " + std::to_string(size) +
                               " bytes: " + error);
  }
  void GrowSlab(std::uint64_t size) {
    if (slab_bytes_ < size) {
      if (slab_) Check(hipFree(slab_), "releasing the smaller slab");
      slab_ = nullptr;
      slab_bytes_ = 0;
      Check(hipMalloc(&slab_, size + kAlignment), "allocating the pass slab");
      slab_bytes_ = size;
    }
    const auto address = reinterpret_cast<std::uintptr_t>(slab_);
    base_ = reinterpret_cast<std::uint8_t*>((address + kAlignment - 1) / kAlignment * kAlignment);
  }

  Kind kind_ = Kind::kUnused;
  std::unique_ptr<gufo::mem::ScratchArena> scratch_;
  std::uint64_t carved_ = 0;
  void* slab_ = nullptr;
  std::uint64_t slab_bytes_ = 0;
  std::uint8_t* base_ = nullptr;
  std::uint64_t size_ = 0;
  std::uint64_t offset_ = 0;
  std::uint64_t taken_ = 0;
  std::size_t requests_ = 0;
  double map_ms_ = 0;
  double release_ms_ = 0;
  bool active_ = false;
};
}  // namespace

std::unique_ptr<PassArena> CreateDevicePassArena() {
  return std::make_unique<DevicePassArena>();
}

LiveMemory QueryLiveMemory() {
  const auto device = gufo::hip::QueryAdmissionMemory();
  if (!device) throw std::runtime_error("REAX admission: hipMemGetInfo failed");
  const std::uint64_t host = gufo::mem::HostAvailableBytes();
  LiveMemory out;
  out.free_bytes = std::min<std::uint64_t>(device->free_bytes, host);
  out.detail = gufo::json::Value::object();
  out.detail["device_free_bytes"] = device->free_bytes;
  out.detail["hip_free_bytes"] = device->hip_free_bytes;
  out.detail["host_available_bytes"] = host;
  return out;
}
}  // namespace reax
