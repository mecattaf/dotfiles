// SPDX-License-Identifier: Apache-2.0
// S2: per-request D3 token count on the native protocol. stdin: JSONL {"id","request"}; stdout: JSONL
// {"id","tokens":sum of every question row's ids (== official parts.d3u.tokens: qwen35.py _request_plan,
// n_tokens = sum(len(ids)) over one row per question)} or {"id","error"}.
#include "d3/protocol.hpp"
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
static std::string Read(const char* p) {
  std::ifstream in(p); if (!in) throw std::runtime_error(std::string("cannot read ") + p);
  return {std::istreambuf_iterator<char>(in), {}};
}
int main(int argc, char** argv) {
  const bool dump = argc == 4 && std::string(argv[3]) == "--dump";
  if (argc != 3 && !dump) { std::cerr << "usage: d3_token_count_probe tokenizer.json decision_config.json [--dump] < requests.jsonl\n"; return 2; }
  std::string error;
  auto tok = gufo::tokenization::QwenTokenizer::CreateFromTokenizerJson(Read(argv[1]), 248320, &error);
  if (!tok) { std::cerr << error << '\n'; return 1; }
  const auto config = gufo::json::parse(Read(argv[2]));
  std::vector<std::string> codes;
  for (const auto& c : config.find("codes")->items()) codes.push_back(c.str());
  std::string line;
  while (std::getline(std::cin, line)) {
    if (line.empty()) continue;
    reax::Value out = reax::Value::object();
    try {
      const auto row = gufo::json::parse(line);
      out["id"] = *row.find("id");
      unsigned long long total = 0;
      auto rows = reax::Value::array();
      for (const auto& r : reax::d3::Encode(*row.find("request"), *tok, codes, 100000000)) {
        total += r.ids.size();
        if (dump) {  // --dump: the rendered prompt and its ids per question row (for tokenizer-level reproducers)
          reax::Value d = reax::Value::object(); d["prompt"] = r.prompt;
          auto ids = reax::Value::array();
          for (auto i : r.ids) ids.push_back(static_cast<unsigned long long>(i));
          d["ids"] = std::move(ids); rows.push_back(std::move(d));
        }
      }
      if (dump) out["rows"] = std::move(rows);
      out["tokens"] = total;
    } catch (const std::exception& e) { out["error"] = std::string(e.what()); }
    std::cout << out.dump() << '\n';
  }
}
