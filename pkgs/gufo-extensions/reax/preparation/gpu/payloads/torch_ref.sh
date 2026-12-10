#!/usr/bin/env bash
# GPU payload: official-code Torch reference script via the prepared compute_python wrapper.
# Env: REF_SCRIPT (abs path, e.g. /tmp/reax-gpu-qualification/repo/.../d3_reference.py), REF_ARGS (string, word-split).
# The scripts remove the GPU-hiding variables themselves.
set -uo pipefail
OUT=${1:?out dir}
: "${REF_SCRIPT:?}"
PYTHON3=${PYTHON3:-/etc/profiles/per-user/tom/bin/python3}
cd /tmp/reax-reference-prep || exit 1
# shellcheck disable=SC2086
"$PYTHON3" /tmp/reax-model-prep/tools/compute_python.py "$REF_SCRIPT" --run-gpu ${REF_ARGS:-} --out "$OUT"
