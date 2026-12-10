#!/usr/bin/env bash
# E5 integration GPU payload: up to six sequential `gufo decide --jsonl`
# processes in one kit job, each recording per-request epoch times and GTT.
# Env EXT = the module directory every pass loads (ext-r1 or a rebuild);
# ASBUILT_EXT = the checkpoint module (default the kit's ext).
# Env PASS1..PASS6 = "tag|ext|model|context|requests":
#   ext       r1 ($EXT) or asbuilt ($ASBUILT_EXT)
#   model     absolute development profile, or the official release directory
#   requests  absolute {id, request} JSONL
# Results go to $RUNS/<tag>/ (resumable) and are copied into the job dir.
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification; W=$Q/wp/E5
EXT=${EXT:?module directory}; ASBUILT_EXT=${ASBUILT_EXT:-$Q/ext}; RUNS=${RUNS:-$W/runs}
GUFO=/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo
PY=/etc/profiles/per-user/tom/bin/python3
unset GUFO_SDK_DIR REAX_TRACE_DIR
RC=0
for i in 1 2 3 4 5 6; do
  v=PASS$i; spec=${!v:-}; [ -n "$spec" ] || continue
  IFS='|' read -r tag ext model ctx reqs <<<"$spec"
  case "$ext" in r1) X=$EXT;; asbuilt) X=$ASBUILT_EXT;; *) echo "bad ext $ext"; exit 2;; esac
  case "$tag" in *[!A-Za-z0-9._-]*|"") echo "bad tag"; exit 2;; esac
  D=$RUNS/$tag; mkdir -p "$D"
  echo "pass$i start $(date -u +%T) $(date +%s.%3N) tag=$tag ext=$X model=$model context=$ctx requests=$reqs"
  GUFO_EXTENSIONS_DIR=$X "$PY" -I "$Q/run/payloads/wp/e5_driver.py" --requests "$reqs" --out "$D/results.jsonl" -- \
    "$GUFO" decide --model "$model" --context "$ctx" --jsonl 2>>"$D/gufo.stderr"; r=$?
  echo "pass$i rc=$r $(date -u +%T) $(date +%s.%3N)"
  cp -f "$D/results.jsonl" "$OUT/$tag.results.jsonl" 2>/dev/null
  cp -f "$D/gufo.stderr" "$OUT/$tag.gufo.stderr" 2>/dev/null
  [ "$r" -eq 0 ] || RC=$r
done
exit $RC
