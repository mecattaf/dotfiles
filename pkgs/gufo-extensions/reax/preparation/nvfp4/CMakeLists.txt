cmake_minimum_required(VERSION 3.21)
project(reax_nvfp4_preparation LANGUAGES CXX)
set(GUFO_SOURCE_DIR "" CACHE PATH "Pinned Gufo source for its public JSON parser")
set(GUFO_RUST_LIBRARY "" CACHE FILEPATH "Built pinned Gufo Rust archive")
add_executable(nvfp4_cpu_probe tools/cpu_probe.cpp
  "${GUFO_SOURCE_DIR}/src/formats/json/cpp/json.cpp")
target_compile_features(nvfp4_cpu_probe PRIVATE cxx_std_20)
target_include_directories(nvfp4_cpu_probe PRIVATE src "${GUFO_SOURCE_DIR}"
  "${GUFO_SOURCE_DIR}/include" "${GUFO_SOURCE_DIR}/src/formats/json/include")
target_compile_options(nvfp4_cpu_probe PRIVATE -O2 -Wall -Wextra -Wpedantic
  -Werror -fno-fast-math -ffp-contract=off -frounding-math)
target_link_libraries(nvfp4_cpu_probe PRIVATE "${GUFO_RUST_LIBRARY}" dl pthread m)
