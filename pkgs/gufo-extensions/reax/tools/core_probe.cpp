// SPDX-License-Identifier: MIT
#include "core.hpp"

#include <iostream>
#include <string>
#include <vector>

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    try {
      const auto input = gufo::json::parse(line);
      const auto* request = input.find("request");
      const auto* parts = input.find("parts");
      if (!request || !parts || !parts->is_array())
        throw std::invalid_argument("probe needs request and parts array");
      const auto questions = reax::Questions(*request);
      std::vector<reax::PartResult> values;
      for (const auto& part : parts->items()) {
        const auto* distributions = part.find("distributions");
        if (!distributions) throw std::invalid_argument("missing distributions");
        values.push_back({part.member_str("name"), part.member_double("weight", 0), *distributions});
      }
      reax::Value out = reax::Value::object();
      out["answers"] = reax::Mix(questions, values);
      std::cout << out.dump() << '\n';
    } catch (const std::exception& error) {
      reax::Value out = reax::Value::object();
      out["error"] = error.what();
      std::cout << out.dump() << '\n';
    }
  }
}
