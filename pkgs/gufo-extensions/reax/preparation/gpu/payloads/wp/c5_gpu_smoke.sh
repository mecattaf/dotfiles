#!/usr/bin/env bash
# C5 GPU payload: the gpu-labelled ctest entry reax.gpu.smoke from the build of the
# exported tree inside a Gufo 0.41.0 source tree (wp/C5/build, configured with
# REAX_TEST_MODEL_ROOT), then the same test binary without a model root, which must
# exit 77. Writes ctest.log and skip.log into the job directory ($1).
set -uo pipefail
OUT=${1:?out dir}
B=/tmp/reax-gpu-qualification/wp/C5/build
CTEST=/nix/store/rlpcs1h48m058z811xxkn5672v77p5qj-cmake-4.4.4/bin/ctest
EXE=$B/extensions/build/reax/build/reax_gpu_smoke_test
cd "$B" || exit 2
echo "ctest start $(date -u +%T)"
"$CTEST" -R '^reax\.gpu\.smoke$' --output-on-failure --timeout 800 >"$OUT/ctest.log" 2>&1
rc=$?
echo "ctest rc=$rc $(date -u +%T)"
"$EXE" >"$OUT/skip.log" 2>&1
skip=$?
echo "no-root rc=$skip"
[ "$rc" -eq 0 ] && [ "$skip" -eq 77 ]
