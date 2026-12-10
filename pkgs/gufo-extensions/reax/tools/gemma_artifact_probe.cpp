// SPDX-License-Identifier: MIT
// Calls the actual native donor binder on a mapped artifact. CPU only.
#include <gufo/ext/gguf_reader.hpp>

#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>

#include "gemma/protocol.hpp"
#include "gemma/donor/weights.hpp"

int main(int argc, char** argv) {
  reax::Value result = reax::Value::object();
  result["gpu_used"] = false;
  try {
    if (argc != 3 && !(argc == 4 && std::string(argv[3]) == "--q8-candidate"))
      throw std::invalid_argument("gemma_artifact_probe weights.gguf decision_config.json [--q8-candidate]");
    std::string error;
    const auto reader = gufo::core::GgufReader::OpenFile(argv[1], &error);
    if (!reader) throw std::runtime_error(error);
    std::ifstream input(argv[2], std::ios::binary);
    if (!input) throw std::runtime_error("cannot read decision configuration");
    const auto config = gufo::json::parse(std::string(std::istreambuf_iterator<char>(input), {}));
    reax::gemma::ValidateSidecar(*reader, config);
    reax::gemma::ValidateArtifactPrecision(*reader,
        argc == 4 ? reax::gemma::ArtifactPrecision::kQ8Candidate
                  : reax::gemma::ArtifactPrecision::kReference16);
    const auto weights = reax::gemma::native_donor::ModelWeights::Bind(*reader, &error);
    if (!weights) throw std::runtime_error(error);
    const auto* head = reader->FindTensor("reax.readout.weight");
    if (!head || head->type != gufo::core::GgmlType::kF32 ||
        head->dimensions != std::vector<std::uint64_t>{5376, 255})
      throw std::runtime_error("missing trained Gemma FP32 readout");
    const auto& geometry = weights->config;
    result["accepted"] = true;
    result["part"] = std::string(reader->GetMetadataString("reax.part").value_or(""));
    result["release_revision"] = std::string(reader->GetMetadataString("reax.release_revision").value_or(""));
    result["tensors"] = reader->GetTensors().size();
    result["layers"] = weights->layers.size();
    result["hidden"] = static_cast<unsigned long long>(geometry.hidden_size);
    result["ffn"] = static_cast<unsigned long long>(geometry.ffn_size);
    result["heads"] = static_cast<unsigned long long>(geometry.num_heads);
    result["global_head_dim"] = static_cast<unsigned long long>(geometry.head_dim_global);
    result["sliding_head_dim"] = static_cast<unsigned long long>(geometry.head_dim_sliding);
    result["vocab"] = static_cast<unsigned long long>(weights->vocab_size);
    result["readout_f32"] = true;
    result["binding"] = "actual_native_ModelWeights_Bind";
    std::cout << result.dump() << '\n';
    return 0;
  } catch (const std::exception& exception) {
    result["accepted"] = false;
    result["error"] = exception.what();
    std::cout << result.dump() << '\n';
    return 2;
  }
}
