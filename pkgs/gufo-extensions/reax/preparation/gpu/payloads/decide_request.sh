#!/usr/bin/env bash
# GPU payload (G0): one `gufo decide --request` per file listed in REQUEST_FILES (space separated abs paths).
# Env: PROFILE, REQUEST_FILES, CONTEXT (default 8192), GUFO (default as-built). Writes $OUT/resp-<n>.json, resp-<n>.err, timing.tsv.
set -uo pipefail
OUT=${1:?out dir}
: "${PROFILE:?}" "${REQUEST_FILES:?}"
GUFO=${GUFO:-/nix/store/v35scyj8adc4py26ja27xmvbm949vkmy-gufo-with-extensions-0.41.0/bin/gufo}
rc=0; n=0
for f in $REQUEST_FILES; do
  n=$((n+1)); s=$(date +%s.%3N)
  "$GUFO" decide --model "$PROFILE" --context "${CONTEXT:-8192}" --request "$f" >"$OUT/resp-$n.json" 2>"$OUT/resp-$n.err" </dev/null
  r=$?; e=$(date +%s.%3N)
  printf '%s\t%s\t%s\t%s\t%s\n' "$n" "$f" "$s" "$e" "$r" >>"$OUT/timing.tsv"
  [ $r -ne 0 ] && rc=$r
done
exit $rc
