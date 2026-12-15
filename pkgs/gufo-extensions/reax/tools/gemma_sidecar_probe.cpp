// SPDX-License-Identifier: MIT
// CPU-only binding check: no model upload, HIP calls or inference.
#include <gufo/ext/gguf_reader.hpp>

#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>

#include "gemma/protocol.hpp"

int main(int argc, char** argv) {
  reax::Value result = reax::Value::object();
  result["gpu_used"] = false;
  try {
    if (argc != 3)
      throw std::invalid_argument("gemma_sidecar_probe tokenizer.gguf decision_config.json");
    std::string error;
    const auto reader = gufo::core::GgufReader::OpenFile(argv[1], &error);
    if (!reader) throw std::runtime_error(error);
    std::ifstream input(argv[2], std::ios::binary);
    if (!input) throw std::runtime_error("cannot read decision configuration");
    const auto config = gufo::json::parse(std::string(std::istreambuf_iterator<char>(input), {}));
    reax::gemma::ValidateSidecar(*reader, config);
    result["accepted"] = true;
    std::cout << result.dump() << '\n';
    return 0;
  } catch (const std::exception& exception) {
    result["accepted"] = false;
    result["error"] = exception.what();
    std::cout << result.dump() << '\n';
    return 2;
  }
}
