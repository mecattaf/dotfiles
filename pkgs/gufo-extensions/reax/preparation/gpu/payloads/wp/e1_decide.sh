#!/usr/bin/env bash
# E1 development GPU payload: one component member over a request list with the
# E1 dev module (wp/E1/ext), recording per-request epoch times and GTT.
# Env: PROFILE (abs component profile), CONTEXT, REQS (abs JSONL of {id, request}),
#      TAG (run name), EXT (optional extensions dir; default wp/E1/ext).
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification; W=$Q/wp/E1
: "${PROFILE:?}" "${CONTEXT:?}" "${REQS:?}" "${TAG:?}"
GUFO=/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo
export GUFO_EXTENSIONS_DIR=${EXT:-$W/ext}; unset GUFO_SDK_DIR REAX_TRACE_DIR
PY=/etc/profiles/per-user/tom/bin/python3
D=$W/runs/$TAG; mkdir -p "$D"
echo "start $(date -u +%T) tag=$TAG context=$CONTEXT ext=$GUFO_EXTENSIONS_DIR"
"$PY" -I "$Q/run/payloads/wp/e1_driver.py" --requests "$REQS" --out "$D/results.jsonl" -- \
  "$GUFO" decide --model "$PROFILE" --context "$CONTEXT" --jsonl 2>"$OUT/gufo.stderr"; RC=$?
echo "driver rc=$RC $(date -u +%T)"
cp -f "$D/results.jsonl" "$OUT/" 2>/dev/null; cp -f "$OUT/gufo.stderr" "$D/gufo.stderr" 2>/dev/null
exit $RC
