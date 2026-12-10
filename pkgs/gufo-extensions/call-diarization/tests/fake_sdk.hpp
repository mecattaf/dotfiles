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
  bool no_activity{false};
  bool probabilities_fail{false};
  bool invalid_probability{false};
  bool postprocess_fail{false};
  bool postprocess_invalid_bounds{false};
  bool postprocess_invalid_slot{false};
  bool postprocess_oversize{false};
  bool postprocess_grow{false};
  std::int64_t posterior_frames{100};
  int posterior_speakers{8};
  double posterior_period{0.01};
  int activity_calls{0};
  int postprocess_calls{0};
  int calls{0};
  std::uint64_t output_cap{0};
  int context{0};
  bool strict{false};
  std::string language;
  std::string instructions;
};
extern State state;
}
