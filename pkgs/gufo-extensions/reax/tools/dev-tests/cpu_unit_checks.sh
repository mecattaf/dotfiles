#!/usr/bin/env bash
# O1 CPU unit tests: standalone REAX core/profile/gemma-contract tests, no GPU.
set -euo pipefail
O1=/tmp/reax-gpu-qualification/o1
CMAKE=/nix/store/rlpcs1h48m058z811xxkn5672v77p5qj-cmake-4.4.4/bin/cmake
NINJA=/nix/store/nyjr5b3ib747yls4n9jq5ijr6wqg6wdc-ninja-1.13.2/bin/ninja
CXX=/nix/store/r5ri78axx1qggkjq3vawywlzglg70b5w-gcc-wrapper-16.2.0/bin/g++
SDK=/tmp/reax-gufo-sdk
RUST=$O1/cargo-target/release/libgufo_json.a
BUILD=$O1/cpu-build
export PATH=/nix/store/nyjr5b3ib747yls4n9jq5ijr6wqg6wdc-ninja-1.13.2/bin:$PATH
"$CMAKE" -S "$O1/cpu-src" -B "$BUILD" -G Ninja -DCMAKE_MAKE_PROGRAM="$NINJA" \
  -DCMAKE_CXX_COMPILER="$CXX" -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DGUFO_SOURCE_DIR="$SDK" -DGUFO_RUST_LIBRARY="$RUST" >"$O1/logs/cpu-configure.log" 2>&1
"$NINJA" -C "$BUILD" -j 8 reax_core_test reax_profile_test reax_core_probe >"$O1/logs/cpu-build.log" 2>&1
echo "== core_test"; "$BUILD/reax_core_test"
echo "== profile_test"; "$BUILD/reax_profile_test"
# Gemma decision contract (Expand, Readout, RawReadout): only the contract TU,
# unused GGUF validation is discarded by section GC.
"$CXX" -std=c++20 -O2 -Wall -Wextra -Werror -ffunction-sections -fdata-sections \
  -I"$O1/cpu-src/src" -I"$O1/cpu-src/src/gemma" -I"$SDK/include" -I"$SDK" \
  "$O1/cpu-src/tests/gemma_contract_test.cpp" "$O1/cpu-src/src/gemma/decision_contract.cpp" \
  -Wl,--gc-sections -o "$BUILD/reax_gemma_contract_test" >"$O1/logs/gemma-contract-build.log" 2>&1
echo "== gemma_contract_test"; "$BUILD/reax_gemma_contract_test"
echo "== ctest"; (cd "$BUILD" && /nix/store/rlpcs1h48m058z811xxkn5672v77p5qj-cmake-4.4.4/bin/ctest --output-on-failure)
