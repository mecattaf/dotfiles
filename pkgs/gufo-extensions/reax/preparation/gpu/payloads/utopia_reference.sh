#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# GPU payload (Q1): Utopia Torch T1 reference from the plain BF16 checkpoint (preparation/reference/utopia_reference.py),
# run INSIDE a gpu_job.sh payload slot: bash run/gpu_job.sh q1-utopia-t1 run/payloads/utopia_reference.sh 1800 85
# Stage as /tmp/reax-gpu-qualification/run/payloads/utopia_reference.sh. Outputs: $Q/refs/torch-utopia/.
set -uo pipefail
OUT=${1:?out dir}
Q=/tmp/reax-gpu-qualification
EXT=$Q/repo/pkgs/gufo-extensions/reax
RELEASE=/mnt/library/weights/reax-1.4-release; TF=/tmp/reax-reference-prep/vendor
REQ=${UTOPIA_REQUESTS:-$Q/data/pset.requests.jsonl}; OFFICIAL=$Q/data/pset.official.jsonl; TRACE_IDS=$Q/data/pset.trace-ids.txt
REFS=$Q/refs/torch-utopia
for f in "$REQ" "$EXT/preparation/reference/utopia_reference.py" "$EXT/preparation/reference/karpo_reference.py" "$EXT/preparation/reference/gemma_reference.py"; do
  [ -r "$f" ] || { echo "missing $f" >&2; exit 66; }
done
mkdir -p "$REFS/traces"
TRACE=(); [ -r "$TRACE_IDS" ] && TRACE=(--trace-requests "@$TRACE_IDS")
OFF=(); [ -r "$OFFICIAL" ] && OFF=(--official "$OFFICIAL")
cd "$REFS" || exit 65
python3 /tmp/reax-model-prep/tools/compute_python.py "$EXT/preparation/reference/utopia_reference.py" --run-gpu \
  --release "$RELEASE" --transformers-source "$TF" --requests "$REQ" "${OFF[@]}" \
  --trace-flagged --trace-dir "$REFS/traces" "${TRACE[@]}" --resume --min-avail-gib 10 --output "$REFS/results.jsonl"
RC=$?
cp -f "$REFS/results.jsonl" "$REFS/results.meta.json" "$OUT/" 2>/dev/null
exit $RC
