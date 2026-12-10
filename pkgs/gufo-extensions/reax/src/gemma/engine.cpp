// SPDX-License-Identifier: Apache-2.0
#include "engine.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <gufo/ext/host.hpp>
#include "hip/device_model.hpp"
#include "hip/executor.hpp"
#include "release_defaults.hpp"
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

template <typename T>
T CheckedCapacity(T source, std::uint32_t max_tokens) {
  // Refuse before the upload, not after it.
  if (max_tokens == 0 || max_tokens > 32768)
    throw std::invalid_argument("karpo max_tokens must be1..32768");
  return source;
}

// The dev route's source for a reader: the part is the one the GGUF names.
std::shared_ptr<const WeightSource> SourceOf(
    std::shared_ptr<const gufo::core::GgufReader> reader) {
  if (!reader) throw std::invalid_argument("Gemma engine needs the validated artifact reader");
  const auto part = reader->GetMetadataString("reax.part");
  if (part != "utopia" && part != "karpo")
    throw std::runtime_error("GGUF is not a REAX Gemma member checkpoint");
  return OpenGgufSource(std::move(reader),
                        part == "utopia" ? GemmaPart::kUtopia : GemmaPart::kKarpo);
}

// Every weight allocation carries this zeroed tail (device_model.cpp).
constexpr std::uint64_t kUploadTail = 4096;

std::uint64_t Align256(std::uint64_t bytes) { return (bytes + 255) / 256 * 256; }

// The uploader's layout of one projection group (one tensor, or the fused
// q|k|v or gate|up rows), or of any other tensor.
std::uint64_t GroupBytes(std::initializer_list<const donor::TensorRef*> parts) {
  const donor::TensorRef& first = **parts.begin();
  if (first.nv_scales == nullptr) {
    std::uint64_t bytes = 0;
    for (const auto* t : parts) bytes += t->SizeBytes();
    return bytes + kUploadTail;
  }
  // compressed-tensors NVFP4: packed nibbles and block scales, then one FP32
  // 1 / weight_global_scale per row on a 256-byte boundary.
  std::uint64_t rows = 0;
  for (const auto* t : parts) rows += t->rows;
  return Align256(rows * (first.cols / 2) + rows * (first.cols / 16)) +
         rows * sizeof(float) + kUploadTail;
}
bool Fuses(std::initializer_list<const donor::TensorRef*> parts) {
  const donor::TensorRef& first = **parts.begin();
  for (const auto* t : parts) {
    if (t->empty() || t->cols != first.cols || t->experts != 1 ||
        (t->nv_scales != nullptr) != (first.nv_scales != nullptr) ||
        (first.nv_scales == nullptr &&
         (t->type != first.type || t->type == gufo::core::GgmlType::kF32)))
      return false;
  }
  return true;
}
}  // namespace

// Capacity-independent: uploaded once per Engine.
struct Engine::Weights {
  std::shared_ptr<const WeightSource> source;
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
  bool prefix_reuse = kGemmaPrefixReuse;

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
    : Engine(SourceOf(CheckedCapacity(std::move(reader), max_tokens)), max_tokens) {}

Engine::Engine(std::shared_ptr<const gufo::core::GgufReader> reader)
    : Engine(SourceOf(std::move(reader))) {}

Engine::Engine(std::shared_ptr<const WeightSource> source, std::uint32_t max_tokens)
    : Engine(CheckedCapacity(std::move(source), max_tokens)) {
  Reserve(max_tokens);
}

Engine::Engine(std::shared_ptr<const WeightSource> source)
    : impl_(std::make_unique<Impl>()) {
  auto& m = impl_->weights;
  std::string error;
  m.source = std::move(source);
  if (!m.source) throw std::invalid_argument("Gemma engine needs a weight source");
  // The source bound and validated the tensors, the released dense 31B
  // geometry and the dedicated FP32 head (and, for a GGUF, the explicit
  // bidirectional karpo-blocks checkpoint metadata).
  const auto& weights = m.source->Weights();
  ValidateReleasedGeometry(weights.config);
  m.readout = m.source->Readout();
  if (m.readout.size() != std::size_t{255} * 5376)
    throw std::runtime_error("the Gemma readout must be dedicated F32[255,5376]");
  const auto started = std::chrono::steady_clock::now();
  const donor::rocm::DeviceModel::Materializer materialize =
      [&](const donor::TensorRef& tensor, std::span<std::uint8_t> out) {
        m.source->Materialize(tensor, out);
      };
  m.device = donor::rocm::DeviceModel::Upload(weights, m.source->Regions(),
      WeightBytes(*m.source), materialize, donor::PrefillWeights::kOff, &error);
  if (!m.device) throw std::runtime_error(error);
  const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                      std::chrono::steady_clock::now() - started).count();
  LogInfo("gemma weights uploaded: bytes=" + std::to_string(m.device->resident_bytes()) +
      " ms=" + std::to_string(ms) + " source=" + m.source->Describe());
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

std::uint64_t Engine::WeightBytes(const WeightSource& source) {
  // DeviceModel::Upload's allocations, in its own order: one per tensor or
  // fused projection group, each with its zeroed tail.
  const auto& w = source.Weights();
  const auto one = [](const donor::TensorRef& t) {
    return t.empty() ? std::uint64_t{0} : GroupBytes({&t});
  };
  std::uint64_t bytes = one(w.token_embd);
  if (!w.TiedOutput()) bytes += one(w.output);
  bytes += one(w.output_norm);
  bytes += w.rope_factors.values.size() * sizeof(float) + kUploadTail;
  for (const auto& l : w.layers) {
    if (!l.attn_k.empty() && !l.attn_v.empty() && Fuses({&l.attn_q, &l.attn_k, &l.attn_v}))
      bytes += GroupBytes({&l.attn_q, &l.attn_k, &l.attn_v});
    else if (!l.attn_k.empty() && Fuses({&l.attn_q, &l.attn_k}))
      bytes += GroupBytes({&l.attn_q, &l.attn_k}) + one(l.attn_v);
    else
      bytes += one(l.attn_q) + one(l.attn_k) + one(l.attn_v);
    bytes += Fuses({&l.ffn_gate, &l.ffn_up}) ? GroupBytes({&l.ffn_gate, &l.ffn_up})
                                             : one(l.ffn_gate) + one(l.ffn_up);
    for (const auto* t : {&l.attn_norm, &l.attn_q_norm, &l.attn_k_norm, &l.attn_output,
                          &l.post_attn_norm, &l.ffn_norm, &l.ffn_down, &l.post_ffn_norm})
      bytes += one(*t);
  }
  return bytes;
}

void Engine::SetPrefixReuse(bool on) {
  std::lock_guard lock(impl_->mutex);
  impl_->prefix_reuse = on;
}

bool Engine::prefix_reuse() const {
  std::lock_guard lock(impl_->mutex);
  return impl_->prefix_reuse;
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
  if (impl_->prefix_reuse && !trace && SharedPrefixApplies(source, w.rows)) {
    // One forward of [shared | branch 1 | ... | branch n]; each marker row
    // then reads out as its virtual branch's marker would.
    const auto pass = SharedPrefix(source);
    if (option_counts.size() != pass.markers.size())
      throw std::invalid_argument("karpo option counts do not match marker rows");
    for (const auto options : option_counts)
      if (options == 0 || options > 255)
        throw std::invalid_argument("karpo full virtual sequence/options exceed declared capacity");
    executor.ForwardDecisionShared(cache, source.tokens, pass.shared_rows, pass.branch_rows);
    std::vector<std::vector<float>> result;
    std::vector<float> hidden(5376);
    for (std::size_t i = 0; i < pass.markers.size(); ++i) {
      executor.ReadDecisionHidden(std::span(&pass.markers[i], 1), hidden);
      result.push_back(Readout(hidden, readout, option_counts[i]));
    }
    return result;
  }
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
