#pragma once

#include <hip/hip_bfloat16.h>
#include <hip/hip_runtime.h>
#include <hipblas/hipblas.h>

#include <algorithm>
#include <array>
#include <bit>
#include <cstring>
#include <gufo/ext/platform/prefault.hpp>
#include <limits>
#include <map>
#include <memory>
#include <mutex>
#include <ranges>
#include <span>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "../model_files.hpp"

namespace gufo::models::vibevoice::hip {
inline void Check(hipError_t code, const char* operation) {
  if (code != hipSuccess)
    throw std::runtime_error(std::string(operation) + ": " +
                             hipGetErrorString(code));
}
inline void CheckBlas(hipblasStatus_t code, const char* operation) {
  if (code != HIPBLAS_STATUS_SUCCESS)
    throw std::runtime_error(std::string(operation) + ": " +
                             std::to_string(code));
}
class Stream {
public:
  Stream() {
    Check(hipStreamCreateWithFlags(&value_, hipStreamNonBlocking),
          "create VibeVoice HIP stream");
  }
  ~Stream() {
    if (value_) {
      (void)hipStreamSynchronize(value_);
      (void)hipStreamDestroy(value_);
    }
  }
  Stream(const Stream&) = delete;
  Stream& operator=(const Stream&) = delete;
  operator hipStream_t() const noexcept { return value_; }

private:
  hipStream_t value_{};
};
class Blas {
public:
  explicit Blas(hipStream_t stream) {
    CheckBlas(hipblasCreate(&value_), "create VibeVoice hipBLAS");
    try {
      CheckBlas(hipblasSetStream(value_, stream), "set VibeVoice BLAS stream");
      CheckBlas(hipblasSetAtomicsMode(value_, HIPBLAS_ATOMICS_NOT_ALLOWED),
                "set VibeVoice BLAS atomics");
    } catch (...) {
      (void)hipblasDestroy(value_);
      value_ = nullptr;
      throw;
    }
  }
  ~Blas() {
    if (value_)
      (void)hipblasDestroy(value_);
  }
  Blas(const Blas&) = delete;
  Blas& operator=(const Blas&) = delete;
  operator hipblasHandle_t() const noexcept { return value_; }

private:
  hipblasHandle_t value_{};
};
template<class T>
class Buffer {
public:
  Buffer() = default;
  explicit Buffer(std::size_t n) { Reset(n); }
  ~Buffer() {
    if (p_)
      (void)hipFree(p_);
  }
  Buffer(const Buffer&) = delete;
  Buffer& operator=(const Buffer&) = delete;
  Buffer(Buffer&& o) noexcept
      : p_(std::exchange(o.p_, nullptr)), n_(std::exchange(o.n_, 0)) {}
  Buffer& operator=(Buffer&& o) noexcept {
    if (this != &o) {
      if (p_)
        (void)hipFree(p_);
      p_ = std::exchange(o.p_, nullptr);
      n_ = std::exchange(o.n_, 0);
    }
    return *this;
  }
  void Reset(std::size_t n) {
    if (n == n_)
      return;
    if (p_) {
      Check(hipFree(p_), "hipFree VibeVoice");
      p_ = nullptr;
      n_ = 0;
    }
    if (!n)
      return;
    if (n > std::numeric_limits<std::size_t>::max() / sizeof(T))
      throw std::overflow_error("VibeVoice buffer overflow");
    Check(hipMalloc(reinterpret_cast<void**>(&p_), n * sizeof(T)),
          "hipMalloc VibeVoice");
    n_ = n;
  }
  T* get() const { return p_; }
  std::size_t size() const { return n_; }

private:
  T* p_{};
  std::size_t n_{};
};

// One upload per named tensor, shared by both audio towers and text decoder.
// A bounded staging copy prevents HIP from registering entire mmap shards via
// its pageable transfer cache. No model tensor is evaluated on the CPU.
class DeviceWeights {
public:
  explicit DeviceWeights(std::shared_ptr<ModelFiles> files)
      : files_(std::move(files)) {}
  const hip_bfloat16* Bf16(std::string_view name,
                           std::span<const std::uint64_t> shape) {
    std::lock_guard lock(mutex_);
    const auto tensor = files_->Find(name);
    if (tensor.dtype != safetensors::Dtype::kBF16 ||
        !std::ranges::equal(tensor.shape, shape))
      throw std::invalid_argument("unexpected BF16 tensor " +
                                  std::string(name));
    if (const auto found = weights_.find(name); found != weights_.end())
      return reinterpret_cast<const hip_bfloat16*>(found->second.get());
    Buffer<std::byte> uploaded(tensor.bytes.size());
    std::vector<std::byte> staging(
        std::min<std::size_t>(tensor.bytes.size(), 2U << 20U));
    for (std::size_t at = 0; at < tensor.bytes.size(); at += staging.size()) {
      const auto n = std::min(staging.size(), tensor.bytes.size() - at);
      std::memcpy(staging.data(), tensor.bytes.data() + at, n);
      Check(hipMemcpy(uploaded.get() + at, staging.data(), n,
                      hipMemcpyHostToDevice),
            "upload VibeVoice tensor");
    }
    // The synchronous staged upload completed; no GPU reads this file view.
    platform::ReleaseMappedPages(tensor.bytes.data(), tensor.bytes.size());
    return reinterpret_cast<const hip_bfloat16*>(
        weights_.emplace(std::string(name), std::move(uploaded))
            .first->second.get());
  }

  const hip_bfloat16* Bf16(std::string_view name,
                           std::initializer_list<std::uint64_t> shape) {
    return Bf16(name, std::span(shape.begin(), shape.size()));
  }
  const float* Float(std::string_view name, std::size_t count) {
    std::lock_guard lock(mutex_);
    auto it = float_weights_.find(name);
    if (it != float_weights_.end())
      return it->second.get();
    const auto t = files_->Find(name);
    if (t.shape != std::vector<std::uint64_t>{count} ||
        t.dtype != safetensors::Dtype::kBF16)
      throw std::invalid_argument("unexpected VibeVoice vector " +
                                  std::string(name));
    std::vector<float> values(count);
    for (std::size_t i = 0; i < count; ++i) {
      std::uint16_t bits;
      std::memcpy(&bits, t.bytes.data() + i * 2, 2);
      values[i] = std::bit_cast<float>(std::uint32_t(bits) << 16U);
    }
    Buffer<float> out(count);
    Check(hipMemcpy(out.get(), values.data(), count * sizeof(float),
                    hipMemcpyHostToDevice),
          "upload VibeVoice vector");
    platform::ReleaseMappedPages(t.bytes.data(), t.bytes.size());
    return float_weights_.emplace(std::string(name), std::move(out))
        .first->second.get();
  }
  const std::shared_ptr<ModelFiles>& files() const { return files_; }
  std::size_t Bytes() const {
    std::lock_guard lock(mutex_);
    std::size_t n = 0;
    for (const auto& [_, v] : weights_)
      n += v.size();
    for (const auto& [_, v] : float_weights_)
      n += v.size() * sizeof(float);
    return n;
  }

private:
  mutable std::mutex mutex_;
  std::shared_ptr<ModelFiles> files_;
  std::map<std::string, Buffer<std::byte>, std::less<>> weights_;
  std::map<std::string, Buffer<float>, std::less<>> float_weights_;
};
}  // namespace gufo::models::vibevoice::hip
