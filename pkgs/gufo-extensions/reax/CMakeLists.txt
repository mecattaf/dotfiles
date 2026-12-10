cmake_minimum_required(VERSION 3.21)
project(reax_native_preparation LANGUAGES CXX)
set(GUFO_SOURCE_DIR "" CACHE PATH "Pinned Gufo SDK source checkout")
if(NOT EXISTS "${GUFO_SOURCE_DIR}/include/gufo/ext/decision.hpp")
  message(FATAL_ERROR "GUFO_SOURCE_DIR must name Gufo's public source SDK")
endif()
add_library(reax_core STATIC src/core.cpp src/json_python.cpp src/profile.cpp
  src/release_layout.cpp)
target_compile_features(reax_core PUBLIC cxx_std_20)
target_include_directories(reax_core PUBLIC src "${GUFO_SOURCE_DIR}/include" "${GUFO_SOURCE_DIR}")
target_compile_options(reax_core PRIVATE -Wall -Wextra -Wpedantic -Werror)
set(GUFO_RUST_LIBRARY "" CACHE FILEPATH "Prebuilt Gufo Rust runtime archive for its JSON parser")
if(NOT EXISTS "${GUFO_RUST_LIBRARY}")
  message(FATAL_ERROR "GUFO_RUST_LIBRARY must name a built Gufo libgufo_rust.a")
endif()
add_library(reax_json STATIC "${GUFO_SOURCE_DIR}/src/formats/json/cpp/json.cpp")
target_compile_features(reax_json PUBLIC cxx_std_20)
target_include_directories(reax_json PUBLIC "${GUFO_SOURCE_DIR}" "${GUFO_SOURCE_DIR}/src/formats/json/include")
target_link_libraries(reax_json PUBLIC "${GUFO_RUST_LIBRARY}" dl pthread m)
add_executable(reax_core_probe tools/core_probe.cpp)
target_link_libraries(reax_core_probe PRIVATE reax_core reax_json)
add_executable(reax_core_test tests/core_test.cpp)
target_link_libraries(reax_core_test PRIVATE reax_core reax_json)
add_executable(reax_profile_test tests/profile_test.cpp)
target_link_libraries(reax_profile_test PRIVATE reax_core reax_json)
add_executable(reax_json_python_probe tools/json_python_probe.cpp)
target_link_libraries(reax_json_python_probe PRIVATE reax_core reax_json)
enable_testing()
add_test(NAME reax.core COMMAND reax_core_test)
add_test(NAME reax.profile COMMAND reax_profile_test)

# Development routes and diagnostics (src/dev; not part of the release).
option(REAX_DEV "Build and test the REAX development routes" OFF)
if(REAX_DEV)
  add_library(reax_dev STATIC src/dev/profiles.cpp src/dev/trace_env.cpp
    src/dev/component_runner.cpp)
  target_link_libraries(reax_dev PUBLIC reax_core)
  target_compile_options(reax_dev PRIVATE -Wall -Wextra -Wpedantic -Werror)
  add_executable(reax_dev_test src/dev/dev_test.cpp)
  target_link_libraries(reax_dev_test PRIVATE reax_dev reax_json)
  add_test(NAME reax.dev COMMAND reax_dev_test)
endif()

option(REAX_BUILD_METADATA_PROBES "Build CPU-only native artifact and sidecar guards" OFF)
set(GUFO_CORE_LIBRARY "" CACHE FILEPATH "Built pinned Gufo core archive")
set(GUFO_PLATFORM_LIBRARY "" CACHE FILEPATH "Built pinned Gufo platform archive")
if(REAX_BUILD_METADATA_PROBES)
  if(NOT EXISTS "${GUFO_CORE_LIBRARY}" OR NOT EXISTS "${GUFO_PLATFORM_LIBRARY}")
    message(FATAL_ERROR "Metadata probes require the pinned Gufo core/platform archives")
  endif()
  add_executable(reax_d3_artifact_probe
    tools/d3_artifact_probe.cpp src/d3/artifact.cpp)
  target_link_libraries(reax_d3_artifact_probe PRIVATE reax_core reax_json
    "${GUFO_CORE_LIBRARY}" "${GUFO_PLATFORM_LIBRARY}")
  add_executable(reax_gemma_sidecar_probe
    tools/gemma_sidecar_probe.cpp src/gemma/protocol.cpp)
  target_compile_options(reax_gemma_sidecar_probe PRIVATE
    -ffunction-sections -fdata-sections)
  target_link_options(reax_gemma_sidecar_probe PRIVATE -Wl,--gc-sections)
  target_include_directories(reax_gemma_sidecar_probe PRIVATE
    src/gemma src/gemma/donor)
  target_link_libraries(reax_gemma_sidecar_probe PRIVATE reax_core reax_json
    "${GUFO_CORE_LIBRARY}" "${GUFO_PLATFORM_LIBRARY}")
  add_executable(reax_gemma_artifact_probe
    tools/gemma_artifact_probe.cpp src/gemma/protocol.cpp
    src/gemma/decision_contract.cpp src/gemma/donor/config.cpp src/gemma/donor/weights.cpp)
  target_compile_options(reax_gemma_artifact_probe PRIVATE
    -ffunction-sections -fdata-sections)
  target_link_options(reax_gemma_artifact_probe PRIVATE -Wl,--gc-sections)
  target_include_directories(reax_gemma_artifact_probe PRIVATE
    src/gemma src/gemma/donor)
  target_link_libraries(reax_gemma_artifact_probe PRIVATE reax_core reax_json
    "${GUFO_CORE_LIBRARY}" "${GUFO_PLATFORM_LIBRARY}")
  add_executable(reax_quantization_error_probe tools/quantization_error_probe.cpp)
  target_link_libraries(reax_quantization_error_probe PRIVATE reax_core reax_json
    "${GUFO_CORE_LIBRARY}" "${GUFO_PLATFORM_LIBRARY}")
endif()
