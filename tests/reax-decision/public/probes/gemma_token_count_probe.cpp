// SPDX-License-Identifier: Apache-2.0
// S2: per-request Gemma (Karpo/Utopia) token count on the native protocol. stdin: JSONL {"id","request"}; stdout:
// {"id","tokens":sum of the sequences' layout tokens (== official parts.{karpo,utopia}.tokens: karpo_gemma.py
// encode / encode_block, n_tokens = seq.length or sum(part.length))} or {"id","error"} (limit 32768 per sequence).
#include "protocol.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <fstream>
#include <iostream>
#include <stdexcept>
static reax::Value JsonFile(const std::string& path) {
  std::ifstream in(path); if (!in) throw std::runtime_error("cannot read " + path);
  return gufo::json::parse(std::string(std::istreambuf_iterator<char>(in), {}));
}
int main(int argc, char** argv) {
  if (argc != 3) { std::cerr << "usage: gemma_token_count_probe tokenizer.gguf decision_config.json < requests.jsonl\n"; return 2; }
  std::string error;
  auto reader = gufo::core::GgufReader::OpenFile(argv[1], &error);
  if (!reader) { std::cerr << error << '\n'; return 1; }
  auto tok = reax::gemma::native_donor::Tokenizer::CreateFromGguf(*reader, &error);
  if (!tok) { std::cerr << error << '\n'; return 1; }
  reax::gemma::Protocol protocol(*tok, JsonFile(argv[2]));
  std::string line;
  while (std::getline(std::cin, line)) {
    if (line.empty()) continue;
    reax::Value out = reax::Value::object();
    try {
      const auto row = gufo::json::parse(line);
      out["id"] = *row.find("id");
      unsigned long long total = 0, seqs = 0;
      for (const auto& s : protocol.Encode(*row.find("request"), 32768)) { total += s.layout.tokens.size(); ++seqs; }
      out["tokens"] = total; out["sequences"] = seqs;
    } catch (const std::exception& e) { out["error"] = std::string(e.what()); }
    std::cout << out.dump() << '\n';
  }
}
