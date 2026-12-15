// SPDX-License-Identifier: MIT
#include "core.hpp"

#include <charconv>
#include <cmath>
#include <stdexcept>
#include <string>
#include <system_error>

namespace reax {
namespace {
std::string Number(const Value& value) {
  const auto raw = value.dump(Value::Numbers::kAsParsed);
  // The host parser retains the token, which is essential: 1 and 1.0 are
  // distinct Python JSON values, and Python's integers exceed IEEE precision.
  if (raw.find_first_of(".eE") == std::string::npos) return raw == "-0" ? "0" : raw;
  const double number = value.as_double();
  if (!std::isfinite(number)) throw std::invalid_argument("nonfinite JSON value");
  char buffer[128];
  const auto result = std::to_chars(buffer, buffer + sizeof(buffer), number,
                                    std::chars_format::scientific);
  if (result.ec != std::errc{}) throw std::runtime_error("float formatting failed");
  std::string shortest(buffer, result.ptr);
  const auto marker = shortest.find('e');
  if (marker == std::string::npos) throw std::runtime_error("missing float exponent");
  const auto exponent = std::stoi(shortest.substr(marker + 1));
  auto mantissa = shortest.substr(0, marker);
  const bool negative = !mantissa.empty() && mantissa.front() == '-';
  if (negative) mantissa.erase(0, 1);
  const std::string sign = negative ? "-" : "";
  if (exponent < -4 || exponent >= 16) {
    std::string digits = std::to_string(std::abs(exponent));
    if (digits.size() < 2) digits.insert(0, 2 - digits.size(), '0');
    return sign + mantissa + "e" + (exponent < 0 ? "-" : "+") + digits;
  }
  const auto point = mantissa.find('.');
  if (point != std::string::npos) mantissa.erase(point, 1);
  const int decimal = exponent + 1;
  if (decimal <= 0) return sign + "0." + std::string(-decimal, '0') + mantissa;
  if (static_cast<std::size_t>(decimal) >= mantissa.size())
    return sign + mantissa + std::string(decimal - mantissa.size(), '0') + ".0";
  mantissa.insert(decimal, 1, '.');
  return sign + mantissa;
}
}  // namespace

std::string PythonJson(const Value& value) {
  if (value.is_number()) return Number(value);
  if (value.is_array()) {
    std::string out = "[";
    for (const auto& item : value.items()) {
      if (out.size() > 1) out += ", ";
      out += PythonJson(item);
    }
    return out + "]";
  }
  if (value.is_object()) {
    std::string out = "{";
    for (const auto& [key, item] : value.members()) {
      if (out.size() > 1) out += ", ";
      out += Value(key).dump() + ": " + PythonJson(item);
    }
    return out + "}";
  }
  return value.dump();
}
std::string PythonDescribe(const Value& value) {
  return value.is_string() ? value.str() : PythonJson(value);
}
}  // namespace reax
