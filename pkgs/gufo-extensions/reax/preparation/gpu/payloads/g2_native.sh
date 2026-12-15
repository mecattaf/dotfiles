#!/usr/bin/env bash
# GPU payload (G2): native component run over the P-set, two passes in one job.
#   pass 1 (untraced, timing): all P-set requests, REAX_TRACE_DIR unset
#   pass 2 (traced): only the rows flagged "trace": true, REAX_TRACE_DIR set
# Env: PROFILE (abs component profile), MEMBER (label), CONTEXT (default 8192).
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification
: "${PROFILE:?}" "${MEMBER:?}"
GUFO=/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo
export GUFO_EXTENSIONS_DIR=$Q/ext; unset GUFO_SDK_DIR
PY=/etc/profiles/per-user/tom/bin/python3
D=$Q/refs/native-$MEMBER; mkdir -p "$D/traces"
"$PY" -I - "$Q/data/pset.requests.jsonl" "$D/all.jsonl" "$D/trace.jsonl" <<'PYEOF'
import json, sys
src, a, t = sys.argv[1:4]
fa, ft = open(a, "w"), open(t, "w")
for line in open(src):
    r = json.loads(line)
    o = dict(r["request"]); o["id"] = r["id"]
    s = json.dumps(o, ensure_ascii=False) + "\n"
    fa.write(s)
    if r.get("trace"): ft.write(s)
PYEOF
CTX=${CONTEXT:-8192}
unset REAX_TRACE_DIR
echo "pass1 start $(date -u +%T)"
"$PY" -I "$Q/run/payloads/decide_driver.py" --strip-id --requests "$D/all.jsonl" --out "$D/results.jsonl" -- \
  "$GUFO" decide --model "$PROFILE" --context "$CTX" --jsonl 2>"$OUT/gufo-pass1.stderr"; RC1=$?
echo "pass1 rc=$RC1 $(date -u +%T)"
REAX_TRACE_DIR=$D/traces "$PY" -I "$Q/run/payloads/decide_driver.py" --strip-id --requests "$D/trace.jsonl" --out "$D/results-traced.jsonl" -- \
  "$GUFO" decide --model "$PROFILE" --context "$CTX" --jsonl 2>"$OUT/gufo-pass2.stderr"; RC2=$?
echo "pass2 rc=$RC2 $(date -u +%T)"
cp -f "$D/results.jsonl" "$D/results-traced.jsonl" "$OUT/" 2>/dev/null
[ $RC1 -eq 0 ] && [ $RC2 -eq 0 ]
