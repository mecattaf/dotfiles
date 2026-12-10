// SPDX-License-Identifier: Apache-2.0
#include "engine.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include "hip/device_model.hpp"
#include "hip/executor.hpp"
#include "weights.hpp"
#include <mutex>
#include <stdexcept>

namespace reax::gemma {
namespace donor = reax::gemma::native_donor;
namespace {
std::shared_ptr<const gufo::core::GgufReader> OpenArtifact(const std::string& path) {
  std::string error;
  auto reader = gufo::core::GgufReader::OpenFile(path, &error);
  if (!reader) throw std::runtime_error(error);
  return std::shared_ptr<const gufo::core::GgufReader>(std::move(reader));
}
}  // namespace
struct Engine::Impl {
  std::shared_ptr<const gufo::core::GgufReader> reader;
  std::unique_ptr<donor::ModelWeights> weights;
  std::unique_ptr<donor::rocm::DeviceModel> device;
  std::unique_ptr<donor::rocm::Executor> executor;
  std::unique_ptr<donor::rocm::KvCache> cache;
  std::span<const float> readout;
  std::uint32_t max_tokens;
  std::mutex mutex;
};

Engine::Engine(const std::string& model, std::uint32_t max_tokens)
    : Engine(OpenArtifact(model), max_tokens) {}

Engine::Engine(std::shared_ptr<const gufo::core::GgufReader> reader,
                 std::uint32_t max_tokens)
    : impl_(std::make_unique<Impl>()) {
  if (max_tokens == 0 || max_tokens > 32768)
    throw std::invalid_argument("karpo max_tokens must be1..32768");
  auto& m = *impl_;
  m.max_tokens = max_tokens;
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
  m.weights = std::make_unique<donor::ModelWeights>(std::move(*weights));
  const auto& c = m.weights->config;
  if (c.num_layers != 60 || c.hidden_size != 5376 || c.ffn_size != 21504 ||
      c.num_heads != 32 || c.head_dim_global != 512 || c.head_dim_sliding != 256 ||
      c.sliding_window != 1024 || c.final_logit_softcap != 30.0F || c.HasExperts())
    throw std::runtime_error("REAX karpo requires dense31B exact geometry");
  m.device = donor::rocm::DeviceModel::Upload(*m.weights, *m.reader, nullptr, nullptr,
                                             {}, donor::PrefillWeights::kOff, &error);
  if (!m.device) throw std::runtime_error(error);
  // A decision forward must materialize the entire virtual sequence together:
  // chunked generative prefill would hide future global keys and is forbidden.
  m.executor = std::make_unique<donor::rocm::Executor>(*m.device, max_tokens, 1, max_tokens);
  m.cache = m.executor->CreateCache(max_tokens, &error);
  if (!m.cache) throw std::runtime_error(error);
}
Engine::~Engine() = default;

std::vector<std::vector<float>> Engine::Forward(
    const Layout& source, std::span<const std::uint32_t> option_counts) {
  auto& m = *impl_;
  std::lock_guard lock(m.mutex);
  auto branches = Expand(source);
  if (option_counts.size() != branches.size())
    throw std::invalid_argument("karpo option counts do not match marker rows");
  for (std::size_t i = 0; i < branches.size(); ++i)
    if (branches[i].tokens.size() > m.max_tokens || option_counts[i] == 0 || option_counts[i] > 255)
      throw std::invalid_argument("karpo full virtual sequence/options exceed declared capacity");
  std::vector<std::vector<float>> result;
  std::vector<float> hidden(5376);
  for (std::size_t i = 0; i < branches.size(); ++i) {
    const auto& branch = branches[i];
    m.executor->ForwardDecision(*m.cache, branch.tokens, branch.shared_rows);
    m.executor->ReadDecisionHidden(std::span(&branch.marker, 1), hidden);
    result.push_back(Readout(hidden, m.readout, option_counts[i]));
  }
  return result;
}
} // namespace reax::gemma
