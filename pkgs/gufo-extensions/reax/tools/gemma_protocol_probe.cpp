// SPDX-License-Identifier: Apache-2.0
#include "protocol.hpp"
#include <gufo/ext/gguf_reader.hpp>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <type_traits>

reax::Value JsonFile(const std::string& path) {
  std::ifstream in(path);
  if(!in)throw std::runtime_error("cannot read "+path);
  return gufo::json::parse(std::string(std::istreambuf_iterator<char>(in),{}));
}
template<class T> reax::Value Array(const std::vector<T>& values) {
  auto out=reax::Value::array();for(const auto& v:values) {
    if constexpr(std::is_integral_v<T>)out.push_back(static_cast<unsigned long long>(v));
    else out.push_back(v);
  }return out;
}
int main(int argc,char** argv) {
  if(argc!=4)throw std::invalid_argument("protocol_probe tokenizer.gguf decision_config.json goldens.json");
  std::string error;
  auto reader=gufo::core::GgufReader::OpenFile(argv[1],&error);
  if(!reader)throw std::runtime_error(error);
  auto tokenizer=gufo::models::gemma4::Tokenizer::CreateFromGguf(*reader,&error);
  if(!tokenizer)throw std::runtime_error(error);
  reax::gemma::Protocol protocol(*tokenizer,JsonFile(argv[2]));
  auto goldens=JsonFile(argv[3]);auto out=reax::Value::array();
  for(const auto& test:goldens.find("cases")->items()) {
    const auto sequences=protocol.Encode(*test.find("request"),32768);
    reax::Value result=reax::Value::object();result["id"]=*test.find("id");
    auto seqs=reax::Value::array();
    for(const auto& seq:sequences) {
      reax::Value row=reax::Value::object();
      std::vector<std::string> keys;for(const auto& q:seq.questions)keys.push_back(q.id);
      row["keys"]=Array(keys);row["counts"]=Array(seq.counts);
      row["input_ids"]=Array(seq.layout.tokens);row["positions"]=Array(seq.layout.positions);
      row["segments"]=Array(seq.layout.segments);row["markers"]=Array(seq.layout.markers);
      seqs.push_back(std::move(row));
    }
    result["gemma_sequences"]=std::move(seqs);out.push_back(std::move(result));
  }
  std::cout<<out.dump()<<'\n';
}
