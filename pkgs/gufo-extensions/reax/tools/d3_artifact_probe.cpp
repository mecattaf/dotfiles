// SPDX-License-Identifier: MIT
#include "d3/artifact.hpp"

#include <iostream>
#include <stdexcept>
#include <string>

int main(int argc,char** argv) {
  if(argc!=2) {std::cerr<<"usage: d3_artifact_probe d3.gguf\n";return 2;}
  try {
    std::string error;
    const auto reader=gufo::core::GgufReader::OpenFile(argv[1],&error);
    if(!reader) throw std::runtime_error(error);
    reax::d3::ValidateArtifact(*reader);
    std::cout<<"D3 native CPU artifact guard passed: "<<reader->GetTensors().size()<<" tensors; no HIP calls\n";
  } catch(const std::exception& error) {std::cerr<<error.what()<<'\n';return 1;}
}
