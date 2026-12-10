#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# GPU payload: Karpo Torch reference from the released NVFP4 checkpoint (preparation/reference/karpo_reference.py),
# run INSIDE a gpu_job.sh payload slot (the job holds the GPU lock on fd 9 inside runtime-test --allow-gpu):
#   bash run/gpu_job.sh g1-karpo-w4a16 run/payloads/karpo_reference.sh 3000 85
# Stage as /tmp/reax-gpu-qualification/run/payloads/karpo_reference.sh (never gpu_step.sh / xc_gstep.sh / chain-*.sh).
# Conventions follow payloads/torch_ref.sh (S4): S2 P-set inputs, rows flagged "trace": true are traced, --resume.
# Env (optional):
#   KARPO_ACTIVATION bf16 (default: W4A16 reference, G1) | nvfp4 (W4A4 activation-rounding emulation, O6)
#   KARPO_A4_GEMM    bf16 (default) | fp32 (only with nvfp4)
#   KARPO_REQUESTS   default $Q/data/pset.requests.jsonl;  KARPO_OFFICIAL default $Q/data/pset.official.jsonl
#   KARPO_EXTRA      extra arguments, word-split (e.g. "--limit 10")
# Outputs persist in $Q/refs/torch-karpo-<label>/{results.jsonl,results.meta.json,traces/}; small files copied to $OUT.
set -uo pipefail
OUT=${1:?out dir}
Q=/tmp/reax-gpu-qualification
EXT=$Q/repo/pkgs/gufo-extensions/reax
RELEASE=/mnt/library/weights/reax-1.4-release; TF=/tmp/reax-reference-prep/vendor
REQ=${KARPO_REQUESTS:-$Q/data/pset.requests.jsonl}; OFFICIAL=${KARPO_OFFICIAL:-$Q/data/pset.official.jsonl}
TRACE_IDS=$Q/data/pset.trace-ids.txt
ACT=${KARPO_ACTIVATION:-bf16}; GEMM=${KARPO_A4_GEMM:-bf16}
case "$ACT" in bf16) LABEL=w4a16;; nvfp4) LABEL=w4a4emu-$GEMM;; *) echo "bad KARPO_ACTIVATION $ACT" >&2; exit 64;; esac
REFS=$Q/refs/torch-karpo-$LABEL
MANIFEST=$Q/refs/karpo/o2-karpo-converter-equivalence.json
for f in "$REQ" "$EXT/preparation/reference/karpo_reference.py" "$EXT/preparation/reference/gemma_reference.py" \
         "$EXT/tools/nvfp4_torch_emulation.py" "$MANIFEST"; do
  [ -r "$f" ] || { echo "missing $f (stage the O2 commit into $EXT)" >&2; exit 66; }
done
mkdir -p "$REFS/traces"
TRACE=(); [ -r "$TRACE_IDS" ] && TRACE=(--trace-requests "@$TRACE_IDS")
OFF=(); [ -r "$OFFICIAL" ] && OFF=(--official "$OFFICIAL")
cd "$REFS" || exit 65
# shellcheck disable=SC2086
python3 /tmp/reax-model-prep/tools/compute_python.py "$EXT/preparation/reference/karpo_reference.py" --run-gpu \
  --release "$RELEASE" --transformers-source "$TF" \
  --activation "$ACT" --a4-gemm "$GEMM" --weights-manifest "$MANIFEST" \
  --requests "$REQ" "${OFF[@]}" --trace-flagged --trace-dir "$REFS/traces" "${TRACE[@]}" --resume --min-avail-gib 10 \
  --output "$REFS/results.jsonl" ${KARPO_EXTRA:-}
RC=$?
cp -f "$REFS/results.jsonl" "$REFS/results.meta.json" "$OUT/" 2>/dev/null
exit $RC
