#!/usr/bin/env bash
# GPU payload (Q45): packed Karpo over the frozen S-main prefix on ext-r1 (resident, one member). Adapted from g2b_smain.sh.
# Env: PROFILE (abs component profile), MEMBER (utopia|karpo|d3u), TAG (profile tag), CONTEXT (required),
#      PREFIX (default 344), ROWCAP (per-row token cap for pre-filter; default CONTEXT for d3u/gemma).
# Pre-filters rows the published run marks unsupported for MEMBER or whose official tokens exceed capacity
# (a refusal can end the whole --jsonl session). Exclusions are written to $D/exclusions.json. Resumable.
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification
: "${PROFILE:?}" "${MEMBER:?}" "${TAG:?}" "${CONTEXT:?}"
GUFO=/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo
export GUFO_EXTENSIONS_DIR=${EXT:-$Q/ext-r1}; unset GUFO_SDK_DIR REAX_TRACE_DIR
PY=/etc/profiles/per-user/tom/bin/python3
D=$Q/refs/q45-smain-$MEMBER-$TAG; mkdir -p "$D"
"$PY" -I - "$Q/data/smain.requests.jsonl" "$Q/data/smain.official.jsonl" "$D" "$MEMBER" "${PREFIX:-344}" "$CONTEXT" <<'PYEOF'
import json, sys
src, off, D, member, n, ctx = sys.argv[1:7]; n = int(n); ctx = int(ctx)
reqs = [json.loads(l) for l in open(src)][:n]
offs = {}
for l in open(off):
    o = json.loads(l); offs[o["id"]] = o
keep, excl = [], []
for r in reqs:
    p = offs[r["id"]]["parts"].get(member)
    if p is None or p.get("status") != "used":
        excl.append({"id": r["id"], "reason": "published run marks unsupported: %r" % (p,)}); continue
    # Gemma: official tokens is the per-sequence sum and the limit is per sequence; skip only on the flag above.
    # d3u: caller guarantees CONTEXT >= max per-row need (checked from the token probe).
    o = dict(r["request"]); o["id"] = r["id"]; keep.append(o)
with open(D + "/requests.jsonl", "w") as f:
    for o in keep: f.write(json.dumps(o, ensure_ascii=False) + "\n")
json.dump({"member": member, "prefix": n, "context": ctx, "kept": len(keep), "excluded": excl}, open(D + "/exclusions.json", "w"), indent=1)
print("prefilter: kept %d excluded %d" % (len(keep), len(excl)), file=sys.stderr)
PYEOF
echo "start $(date -u +%T) member=$MEMBER tag=$TAG context=$CONTEXT"
"$PY" -I "$Q/run/payloads/decide_driver.py" --strip-id --requests "$D/requests.jsonl" --out "$D/results.jsonl" -- \
  "$GUFO" decide --model "$PROFILE" --context "$CONTEXT" --jsonl 2>"$OUT/gufo.stderr"; RC=$?
echo "driver rc=$RC $(date -u +%T)"
cp -f "$D/results.jsonl" "$D/exclusions.json" "$OUT/" 2>/dev/null
exit $RC
