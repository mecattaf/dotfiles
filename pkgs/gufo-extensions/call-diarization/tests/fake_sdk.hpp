#pragma once

#include <cstdint>
#include <string>

namespace fake_sdk {
struct State {
  std::uint32_t abi_version{3};
  int default_factory_calls{0};
  bool verified{true};
  bool generation_complete{true};
  int unaligned_words{0};
  bool invalid_bounds{false};
  int calls{0};
  std::uint64_t output_cap{0};
  int context{0};
  bool strict{false};
  std::string language;
  std::string instructions;
};
extern State state;
}
