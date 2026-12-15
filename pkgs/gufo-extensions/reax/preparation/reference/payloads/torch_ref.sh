#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# One official-code Torch reference pass, run INSIDE a gpu_job.sh payload slot (the job already holds the GPU lock on
# descriptor 9, runs inside runtime-test --allow-gpu, and passes $OUT as the only argument to the wrapper that calls
# this file). Modes: d3-row (D3_STATE_ONCE=0, the reference path), d3-state (D3_STATE_ONCE=1), utopia (BF16 Gemma-4).
# Outputs persist in $REFS/torch-<mode>/ so a 3000 s job can be repeated with --resume; small files are copied to $OUT.
# Needs MemAvailable >= 70 GiB (D3) / 85 GiB (Utopia) at preflight: pass that NEED value to gpu_job.sh.
set -uo pipefail
MODE=${1:?mode: d3-row | d3-state | utopia}; OUT=${2:?out dir}
Q=/tmp/reax-gpu-qualification; PREP=/tmp/reax-reference-prep; REFS=$Q/refs/torch-$MODE
RELEASE=/mnt/library/weights/reax-1.4-release; TF=$PREP/vendor
REQ=$Q/data/pset.requests.jsonl; TRACE_IDS=$Q/data/pset.trace-ids.txt
mkdir -p "$REFS/traces"
[ -r "$REQ" ] || { echo "missing $REQ (S2 frozen P-set requests)" >&2; exit 66; }
TRACE=(); [ -r "$TRACE_IDS" ] && TRACE=(--trace-requests "@$TRACE_IDS")  # extra ids; rows flagged "trace": true are always traced
case $MODE in
  d3-row)   SCRIPT=d3_reference.py;    EXTRA=(--state-once 0) ;;
  d3-state) SCRIPT=d3_reference.py;    EXTRA=(--state-once 1) ;;
  utopia)   SCRIPT=gemma_reference.py; EXTRA=(--part part-utopia --part-name utopia --dtype bf16) ;;
  *) echo "unknown mode $MODE" >&2; exit 64 ;;
esac
cd "$PREP" || exit 65
python3 /tmp/reax-model-prep/tools/compute_python.py "$SCRIPT" --run-gpu \
  --release "$RELEASE" --transformers-source "$TF" "${EXTRA[@]}" \
  --requests "$REQ" --official "$Q/data/pset.official.jsonl" --trace-flagged --trace-dir "$REFS/traces" "${TRACE[@]}" --resume --min-avail-gib 10 \
  --output "$REFS/results.jsonl"
RC=$?
cp -f "$REFS/results.jsonl" "$REFS/results.meta.json" "$OUT/" 2>/dev/null
exit $RC
