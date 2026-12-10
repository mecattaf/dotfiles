#!/usr/bin/env bash
# E2 development GPU job (<= 10 min): packed NVFP4 GEMM bitwise checks on
# Karpo layers 0, 29 and 59 plus the 4096-row microbenchmark.
# Run by run/gpu_job.sh <step> <this> 600 <need>; $1 is the job's out dir.
# Inputs (built and extracted beforehand, CPU only):
#   $E2_DIR/build-gpu/nvfp4_gemm_test   (e2_build_tests.sh)
#   $E2_DIR/extract                     (nvfp4_decode_test --extract ... 0,29,59)
set -uo pipefail
OUT=${1:?out dir}
E2_DIR=${E2_DIR:-/tmp/reax-gpu-qualification/wp/E2}
sha256sum "$E2_DIR/build-gpu/nvfp4_gemm_test" "$E2_DIR/extract/manifest.tsv" > "$OUT/inputs.sha256"
"$E2_DIR/build-gpu/nvfp4_gemm_test" "$E2_DIR/extract" "$OUT/e2-nvfp4-gemm-test.json" --bench \
  > "$OUT/test.stdout" 2> "$OUT/test.log"
rc=$?
echo "nvfp4_gemm_test rc=$rc"
exit $rc
