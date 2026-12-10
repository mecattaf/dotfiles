#!/usr/bin/env bash
# R4 development GPU payload: up to four sequential `gufo decide --jsonl`
# processes in one kit job (same-job A/B of Gemma shared-prefix reuse).
# Env PASS1..PASS4 = "tag|ext|profile|context|requests|reuse":
#   ext      a dev module directory name under wp/R4 (ext-a, ...) or asbuilt (the kit's ext)
#   profile  absolute component profile; requests: absolute {id, request} JSONL
#   reuse    1: REAX_DEV_GEMMA_PREFIX_REUSE=1 (shared-prefix pass), 0: per-question passes
# Results go to wp/R4/runs/<tag>/ (resumable, e1_driver.py) and are copied into the job dir.
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification; W=$Q/wp/R4
GUFO=/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo
PY=/etc/profiles/per-user/tom/bin/python3
unset GUFO_SDK_DIR REAX_TRACE_DIR REAX_DEV_GEMMA_PREFIX_REUSE
RC=0
for i in 1 2 3 4; do
  v=PASS$i; spec=${!v:-}; [ -n "$spec" ] || continue
  IFS='|' read -r tag ext profile ctx reqs reuse <<<"$spec"
  case "$ext" in asbuilt) X=$Q/ext;; ext-*) case "$ext" in *[!A-Za-z0-9._-]*) echo "bad ext"; exit 2;; esac; X=$W/$ext;; *) echo "bad ext $ext"; exit 2;; esac
  case "$tag" in *[!A-Za-z0-9._-]*|"") echo "bad tag"; exit 2;; esac
  case "$reuse" in 0|1) ;; *) echo "bad reuse $reuse"; exit 2;; esac
  D=$W/runs/$tag; mkdir -p "$D"
  echo "pass$i start $(date -u +%T) $(date +%s.%3N) tag=$tag ext=$X profile=$profile context=$ctx requests=$reqs reuse=$reuse"
  REAX_DEV_GEMMA_PREFIX_REUSE=$reuse GUFO_EXTENSIONS_DIR=$X "$PY" -I "$Q/run/payloads/wp/e1_driver.py" --requests "$reqs" --out "$D/results.jsonl" -- \
    "$GUFO" decide --model "$profile" --context "$ctx" --jsonl 2>>"$D/gufo.stderr"; r=$?
  echo "pass$i rc=$r $(date -u +%T) $(date +%s.%3N)"
  cp -f "$D/results.jsonl" "$OUT/$tag.results.jsonl" 2>/dev/null
  cp -f "$D/gufo.stderr" "$OUT/$tag.gufo.stderr" 2>/dev/null
  [ "$r" -eq 0 ] || RC=$r
done
exit $RC
