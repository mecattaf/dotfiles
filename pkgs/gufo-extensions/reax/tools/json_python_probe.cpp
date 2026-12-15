// SPDX-License-Identifier: MIT
#include "core.hpp"
#include <iostream>
#include <string>

int main() {
  std::string line;
  while(std::getline(std::cin,line)) {
    try {std::cout<<reax::PythonJson(gufo::json::parse(line))<<'\n';}
    catch(const std::exception& error) {std::cerr<<error.what()<<'\n';return 1;}
  }
}
