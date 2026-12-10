#!/usr/bin/env bash
# E2: build the NVFP4 tests on strix-coordinator (CPU only, no GPU).
# Usage: e2_build_tests.sh <source tree (pkgs/gufo-extensions/reax)> <build dir>
# Toolchain paths are the pinned Gufo 0.41.0 SDK's (profile.cmake).
set -euo pipefail
SRC=${1:?source tree}; B=${2:?build dir}
mkdir -p "$B"
TC=/nix/store/92bpbb2rmrkszhw83x63x7qzj9jsz324-rocm-toolchain/bin
CLR=/nix/store/al4qwi7jfyrdkyb25xsri8b00b1agj1r-clr-10.1
DEVLIBS=/nix/store/gyzwfffwdwj8dpkrasiqd5hkr2adx844-rocm-device-libs-24.0.0-rocm/amdgcn/bitcode
SDK=/nix/store/lsmc924m7rcm3cq4n5i2yx6zyqp3mx2y-gufo-0.41.0-sdk/lib/gufo/sdk/include
HIPCUB=/nix/store/160av6qr7by1fsjfmq7zafcaywyzxv25-hipcub-10.1/include
ROCPRIM=/nix/store/ca21j7i6jid7ig5xmd0gwwhii13m4859-rocprim-10.1/include
GXX=/nix/store/r5ri78axx1qggkjq3vawywlzglg70b5w-gcc-wrapper-16.2.0/bin/g++
"$GXX" -std=c++20 -O2 -Wall -Wextra -Werror -fno-fast-math -ffp-contract=off -pthread \
  "$SRC/tests/nvfp4_decode_test.cpp" -o "$B/nvfp4_decode_test"
# The module's half_gemm.hip.cpp flags (extension.cmake _reax_gemma_hip_options).
"$TC/clang++" -x hip --offload-arch=gfx1151 --rocm-path="$CLR" --rocm-device-lib-path="$DEVLIBS" \
  -D__HIP_PLATFORM_AMD__=1 -std=c++20 -O3 -ffast-math -fno-finite-math-only \
  -Wno-unused-command-line-argument \
  -I"$SRC/src/gemma/donor" -I"$SDK" -I"$HIPCUB" -I"$ROCPRIM" \
  "$SRC/tests/gpu/nvfp4_gemm_test.hip.cpp" "$SRC/src/gemma/donor/hip/nvfp4_gemm.hip.cpp" \
  "$SRC/src/gemma/donor/hip/half_gemm.hip.cpp" \
  -L"$CLR/lib" -Wl,-rpath,"$CLR/lib" -lamdhip64 -o "$B/nvfp4_gemm_test.new"
mv -f "$B/nvfp4_gemm_test.new" "$B/nvfp4_gemm_test"
echo built "$B/nvfp4_decode_test" "$B/nvfp4_gemm_test"
