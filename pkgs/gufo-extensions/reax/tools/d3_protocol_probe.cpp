// SPDX-License-Identifier: Apache-2.0
#include "d3/protocol.hpp"

#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>

namespace {
std::string Read(const char* path) {
  std::ifstream input(path);
  if (!input) throw std::runtime_error(std::string("cannot read ") + path);
  return {std::istreambuf_iterator<char>(input), {}};
}
}  // namespace
int main(int argc, char** argv) {
  if (argc != 4) {
    std::cerr << "usage: d3_protocol_probe tokenizer.json decision_config.json protocol-goldens.json\n";
    return 2;
  }
  try {
    std::string error;
    auto tokenizer = gufo::tokenization::QwenTokenizer::CreateFromTokenizerJson(Read(argv[1]),248320,&error);
    if (!tokenizer) throw std::runtime_error(error);
    const auto config = gufo::json::parse(Read(argv[2]));
    std::vector<std::string> codes;
    for (const auto& code : config.find("codes")->items()) codes.push_back(code.str());
    const auto goldens = gufo::json::parse(Read(argv[3]));
    std::size_t cases = 0, rows = 0;
    for (const auto& fixture : goldens.find("cases")->items()) {
      const auto encoded = reax::d3::Encode(*fixture.find("request"),*tokenizer,codes,131072);
      const auto& expected = fixture.find("d3_rows")->items();
      if (encoded.size()!=expected.size()) throw std::runtime_error("different row count");
      for (std::size_t i=0;i<encoded.size();++i) {
        const auto& actual=encoded[i];
        const auto& wanted=expected[i];
        if (actual.prompt != wanted.member_str("prompt"))
          throw std::runtime_error("prompt differs in "+fixture.member_str("id"));
        if (actual.ids.size()!=wanted.find("ids")->size())
          throw std::runtime_error("token count differs in "+fixture.member_str("id"));
        for (std::size_t j=0;j<actual.ids.size();++j)
          if (actual.ids[j]!=wanted.find("ids")->items()[j].as_size())
            throw std::runtime_error("token id differs in "+fixture.member_str("id"));
        if (actual.state_end!=wanted.member_size("state_block"))
          throw std::runtime_error("state boundary differs in "+fixture.member_str("id"));
        if (actual.question.keys.size()!=wanted.member_size("option_count"))
          throw std::runtime_error("option count differs");
        ++rows;
      }
      ++cases;
    }
    std::cout << "D3 native prompt/token/state-boundary parity: " << cases << " cases, " << rows << " rows passed\n";
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
