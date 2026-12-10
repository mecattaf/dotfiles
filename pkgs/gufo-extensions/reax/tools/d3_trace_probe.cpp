// SPDX-License-Identifier: MIT
// Explicit GPU diagnostic for the later locked qualification window.
#include "d3/engine.hpp"
#include "core.hpp"

#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
std::string Read(const char* path) {
  std::ifstream input(path);
  if(!input) throw std::runtime_error(std::string("cannot read ")+path);
  return {std::istreambuf_iterator<char>(input),{}};
}
std::vector<std::uint32_t> Ids(const reax::Value& input,const char* key) {
  const auto* values=input.find(key);
  if(!values || !values->is_array()) throw std::invalid_argument(std::string("missing token list: ")+key);
  std::vector<std::uint32_t> out;
  for(const auto& value:values->items()) {
    if(!value.is_number() || value.as_double()<0 ||
       value.as_double()>248319 || value.as_double()!=value.as_size())
      throw std::invalid_argument("invalid token/index");
    out.push_back(static_cast<std::uint32_t>(value.as_size()));
  }
  return out;
}
reax::Value Floats(const std::vector<float>& values) {
  auto out=reax::Value::array();
  for(const auto value:values) out.push_back(static_cast<double>(value));
  return out;
}
}  // namespace
int main(int argc,char** argv) {
  if(argc!=4) {std::cerr<<"usage: d3_trace_probe weights.gguf plan.json output.json\n";return 2;}
  try {
    const auto plan=gufo::json::parse(Read(argv[2]));
    const auto ids=Ids(plan,"ids"), ends=Ids(plan,"ends");
    if(ids.size()>1024) throw std::invalid_argument("trace probe is bounded to 1024 tokens");
    std::string error;
    std::shared_ptr<const gufo::core::GgufReader> reader=
        gufo::core::GgufReader::OpenFile(argv[1],&error);
    if(!reader) throw std::runtime_error(error);
    reax::d3::Engine engine(reader,ids.size());
    std::vector<reax::d3::LayerTrace> trace;
    const auto scores=engine.TraceScores(ids,ends,trace);
    auto output=reax::Value::object();
    output["schema"]="reax-d3-layer-trace-v1";
    output["qualified"]=false;
    output["precision"]="BF16 weights, FP16 intermediates, FP32 accumulation and trained readout";
    auto layers=reax::Value::array();
    for(const auto& stage:trace) {
      auto layer=reax::Value::object();
      layer["layer"]=stage.layer;
      layer["question_residuals"]=Floats(stage.question_residuals);
      layers.push_back(std::move(layer));
    }
    auto logits=reax::Value::array();
    for(const auto& row:scores) logits.push_back(Floats(row));
    output["layers"]=std::move(layers);
    output["logits"]=std::move(logits);
    std::ofstream file(argv[3]);
    if(!file) throw std::runtime_error("cannot create explicit trace output");
    file<<output.dump()<<'\n';
    if(!file) throw std::runtime_error("cannot finish trace output");
  } catch(const std::exception& error) {std::cerr<<error.what()<<'\n';return 1;}
}
