// SPDX-License-Identifier: Apache-2.0
#include "engine.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <gufo/ext/host.hpp>
#include "hip/device_model.hpp"
#include "hip/executor.hpp"
#include "weights.hpp"
#include <gufo/ext/experimental/hip_utils.hpp>
#include <gufo/ext/experimental/managed_alloc.hpp>
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <limits>
#include <mutex>
#include <stdexcept>
#include <string>

namespace reax::gemma {
namespace donor = reax::gemma::native_donor;
namespace {
std::shared_ptr<const gufo::core::GgufReader> OpenArtifact(const std::string& path) {
  std::string error;
  auto reader = gufo::core::GgufReader::OpenFile(path, &error);
  if (!reader) throw std::runtime_error(error);
  return std::shared_ptr<const gufo::core::GgufReader>(std::move(reader));
}

constexpr std::size_t kPage = donor::rocm::kDecisionTakeAlign;

// Engine-owned pass memory: one device allocation per take (Gufo's session
// and scratch placement), aligned to 2 MiB as PassAllocator promises, freed
// with the object.
class OwnedPassMemory final : public PassAllocator {
 public:
  OwnedPassMemory() = default;
  OwnedPassMemory(const OwnedPassMemory&) = delete;
  OwnedPassMemory& operator=(const OwnedPassMemory&) = delete;
  ~OwnedPassMemory() override {
    for (void* block : blocks_) gufo::hip::LogCleanupError(hipFree(block));
  }
  void* Take(std::size_t bytes) override {
    void* block = nullptr;
    if (gufo::hip::AllocateDevice(&block, bytes + kPage) != hipSuccess || block == nullptr) {
      (void)hipGetLastError();
      throw std::runtime_error("Gemma pass memory allocation failed (" +
                               std::to_string(bytes) + " bytes)");
    }
    blocks_.push_back(block);
    const auto at = reinterpret_cast<std::uintptr_t>(block);
    return reinterpret_cast<void*>((at + kPage - 1) / kPage * kPage);
  }
 private:
  std::vector<void*> blocks_;
};

// Counts what a workspace takes, so Reserve holds it to PassBytes exactly.
class CountedPass final : public PassAllocator {
 public:
  explicit CountedPass(PassAllocator& inner) : inner_(inner) {}
  void* Take(std::size_t bytes) override {
    void* block = inner_.Take(bytes);
    taken_ += bytes;
    return block;
  }
  [[nodiscard]] std::uint64_t taken() const noexcept { return taken_; }
 private:
  PassAllocator& inner_;
  std::uint64_t taken_ = 0;
};

void LogInfo(const std::string& message) {
  gufo::server::Logger::Log(gufo::server::LogLevel::kInfo, "reax", message);
}

std::shared_ptr<const gufo::core::GgufReader> CheckedCapacity(
    std::shared_ptr<const gufo::core::GgufReader> reader, std::uint32_t max_tokens) {
  // Refuse before the upload, not after it.
  if (max_tokens == 0 || max_tokens > 32768)
    throw std::invalid_argument("karpo max_tokens must be1..32768");
  return reader;
}
}  // namespace

// Capacity-independent: uploaded once per Engine.
struct Engine::Weights {
  std::shared_ptr<const gufo::core::GgufReader> reader;
  std::unique_ptr<donor::ModelWeights> model;
  std::unique_ptr<donor::rocm::DeviceModel> device;
  std::span<const float> readout;
};

// One capacity: rebuilt alone by Reserve. `owned` is declared first so the
// executor and cache that point into it go before it.
struct Engine::Workspace {
  std::unique_ptr<OwnedPassMemory> owned;
  std::unique_ptr<donor::rocm::Executor> executor;
  std::unique_ptr<donor::rocm::KvCache> cache;
  std::uint32_t rows = 0;
};

struct Engine::Impl {
  Weights weights;
  std::unique_ptr<Workspace> workspace;
  mutable std::mutex mutex;

  void Build(std::uint32_t rows, PassAllocator& pass, std::unique_ptr<OwnedPassMemory> owned) {
    if (rows == 0 || rows > 32768)
      throw std::invalid_argument("karpo max_tokens must be1..32768");
    // Release first: the old workspace's memory must not coexist with the new.
    workspace.reset();
    auto next = std::make_unique<Workspace>();
    next->owned = std::move(owned);
    next->rows = rows;
    CountedPass counted(pass);
    // A decision forward must materialize the entire virtual sequence together:
    // chunked generative prefill would hide future global keys and is forbidden.
    next->executor = std::make_unique<donor::rocm::Executor>(*weights.device, rows, counted);
    next->cache = next->executor->CreateDecisionCache(counted);
    if (counted.taken() != PassBytes(rows))
      throw std::logic_error("Gemma workspace took " + std::to_string(counted.taken()) +
                             " bytes, PassBytes says " + std::to_string(PassBytes(rows)));
    workspace = std::move(next);
    LogInfo("gemma pass workspace reserved: rows=" + std::to_string(rows) +
        " bytes=" + std::to_string(counted.taken()));
  }
};

Engine::Engine(const std::string& model, std::uint32_t max_tokens)
    : Engine(OpenArtifact(model), max_tokens) {}

Engine::Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
                 std::uint32_t max_tokens)
    : Engine(CheckedCapacity(std::move(reader), max_tokens)) {
  Reserve(max_tokens);
}

Engine::Engine(std::shared_ptr<const gufo::core::GgufReader> reader)
    : impl_(std::make_unique<Impl>()) {
  auto& m = impl_->weights;
  std::string error;
  m.reader = std::move(reader);
  if (!m.reader) throw std::invalid_argument("Gemma engine needs the validated artifact reader");
  if (m.reader->GetMetadataString("reax.template") != "karpo-blocks-v1" ||
      m.reader->GetMetadataString("reax.attention") != "bidirectional")
    throw std::runtime_error("GGUF is not an explicit bidirectional karpo decision checkpoint");
  const auto* readout = m.reader->FindTensor("reax.readout.weight");
  if (!readout || readout->type != gufo::core::GgmlType::kF32 ||
      readout->dimensions != std::vector<std::uint64_t>{5376, 255})
    throw std::runtime_error("reax.readout.weight must be dedicated F32[255,5376]");
  m.readout = {static_cast<const float*>(readout->data), 255 * 5376};
  auto weights = donor::ModelWeights::Bind(*m.reader, &error);
  if (!weights) throw std::runtime_error(error);
  m.model = std::make_unique<donor::ModelWeights>(std::move(*weights));
  const auto& c = m.model->config;
  if (c.num_layers != 60 || c.hidden_size != 5376 || c.ffn_size != 21504 ||
      c.num_heads != 32 || c.head_dim_global != 512 || c.head_dim_sliding != 256 ||
      c.sliding_window != 1024 || c.final_logit_softcap != 30.0F || c.HasExperts())
    throw std::runtime_error("REAX karpo requires dense31B exact geometry");
  const auto started = std::chrono::steady_clock::now();
  m.device = donor::rocm::DeviceModel::Upload(*m.model, *m.reader, nullptr, nullptr,
                                             {}, donor::PrefillWeights::kOff, &error);
  if (!m.device) throw std::runtime_error(error);
  const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                      std::chrono::steady_clock::now() - started).count();
  LogInfo("gemma weights uploaded: bytes=" + std::to_string(m.device->resident_bytes()) +
      " ms=" + std::to_string(ms));
}
Engine::~Engine() = default;

void Engine::Reserve(std::uint32_t rows, PassAllocator& pass) {
  std::lock_guard lock(impl_->mutex);
  impl_->Build(rows, pass, nullptr);
}

void Engine::Reserve(std::uint32_t rows) {
  std::lock_guard lock(impl_->mutex);
  // Free the old workspace before allocating the new one.
  impl_->workspace.reset();
  auto owned = std::make_unique<OwnedPassMemory>();
  auto& pass = *owned;
  impl_->Build(rows, pass, std::move(owned));
}

void Engine::Release() {
  std::lock_guard lock(impl_->mutex);
  impl_->workspace.reset();
}

std::uint32_t Engine::capacity() const {
  std::lock_guard lock(impl_->mutex);
  return impl_->workspace ? impl_->workspace->rows : 0;
}

std::uint64_t Engine::ResidentBytes() const {
  return impl_->weights.device->resident_bytes();
}

std::vector<std::vector<float>> Engine::Forward(
    const Layout& source, std::span<const std::uint32_t> option_counts,
    std::vector<BranchTrace>* trace) {
  std::lock_guard lock(impl_->mutex);
  if (!impl_->workspace) throw std::runtime_error("Gemma engine has no pass workspace (Reserve first)");
  auto& w = *impl_->workspace;
  auto& executor = *w.executor;
  auto& cache = *w.cache;
  const auto readout = impl_->weights.readout;
  auto branches = Expand(source);
  if (option_counts.size() != branches.size())
    throw std::invalid_argument("karpo option counts do not match marker rows");
  for (std::size_t i = 0; i < branches.size(); ++i)
    if (branches[i].tokens.size() > w.rows || option_counts[i] == 0 || option_counts[i] > 255)
      throw std::invalid_argument("karpo full virtual sequence/options exceed declared capacity");
  std::vector<std::vector<float>> result;
  std::vector<float> hidden(5376);
  if (trace) trace->clear();
  for (std::size_t i = 0; i < branches.size(); ++i) {
    const auto& branch = branches[i];
    if (!trace) {
      executor.ForwardDecision(cache, branch.tokens, branch.shared_rows);
    } else {
      // The donor's own per-layer tap (Executor::SetTapSink) sees x_ after
      // each layer's post-feed-forward norm, residual add and layer scale.
      // Copy the marker row synchronously before the next layer reuses x_.
      BranchTrace stage;
      stage.virtual_tokens = static_cast<std::uint32_t>(branch.tokens.size());
      stage.shared_rows = branch.shared_rows;
      stage.marker = branch.marker;
      stage.layers.assign(std::size_t{60} * 5376, std::numeric_limits<float>::quiet_NaN());
      std::vector<bool> seen(60, false);
      const std::uint32_t marker = branch.marker;
      float* const sink = stage.layers.data();
      executor.SetTapSink([sink, marker, &seen](std::uint32_t layer, const float* rows,
                                                std::uint32_t count, hipStream_t stream) {
        if (layer >= 60 || marker >= count)
          throw std::runtime_error("Gemma trace tap outside the decision forward");
        HIP_CHECK(hipMemcpyAsync(sink + std::size_t{layer} * 5376,
                                 rows + std::size_t{marker} * 5376, 5376 * sizeof(float),
                                 hipMemcpyDeviceToHost, stream));
        HIP_CHECK(hipStreamSynchronize(stream));
        seen[layer] = true;
      });
      struct Untap {
        donor::rocm::Executor& executor;
        ~Untap() { executor.SetTapSink(nullptr); }
      } untap{executor};
      executor.ForwardDecision(cache, branch.tokens, branch.shared_rows);
      if (std::find(seen.begin(), seen.end(), false) != seen.end())
        throw std::runtime_error("Gemma trace missed a decoder layer");
      trace->push_back(std::move(stage));
    }
    executor.ReadDecisionHidden(std::span(&branch.marker, 1), hidden);
    result.push_back(Readout(hidden, readout, option_counts[i]));
    if (trace) {
      trace->back().final_hidden = hidden;
      trace->back().logits = RawReadout(hidden, readout);
    }
  }
  return result;
}
} // namespace reax::gemma
