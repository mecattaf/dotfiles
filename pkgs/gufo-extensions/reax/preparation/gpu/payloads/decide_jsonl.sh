#!/usr/bin/env bash
# GPU payload: batch decisions through `gufo decide --jsonl` (model stays loaded).
# Env (set by the step wrapper via exported variables in the launch line): 
#   PROFILE (abs path), REQUESTS (abs jsonl), CONTEXT (default 8192), RESULTS (default $OUT/results.jsonl),
#   GUFO (default as-built), GUFO_EXTENSIONS_DIR (only with the base binary).
# Resume: rerun with the same RESULTS; completed ids are skipped.
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification
: "${PROFILE:?}" "${REQUESTS:?}"
GUFO=${GUFO:-/nix/store/v35scyj8adc4py26ja27xmvbm949vkmy-gufo-with-extensions-0.41.0/bin/gufo}
RESULTS=${RESULTS:-$OUT/results.jsonl}
PYTHON3=${PYTHON3:-/etc/profiles/per-user/tom/bin/python3}
[ "$GUFO" = /nix/store/v35scyj8adc4py26ja27xmvbm949vkmy-gufo-with-extensions-0.41.0/bin/gufo ] && unset GUFO_EXTENSIONS_DIR
"$PYTHON3" -I "$Q/run/payloads/decide_driver.py" --requests "$REQUESTS" --out "$RESULTS" -- \
  "$GUFO" decide --model "$PROFILE" --context "${CONTEXT:-8192}" --jsonl 2>"$OUT/gufo.stderr"
