#!/usr/bin/env bash
# GPU payload (E3, dev qualification): D3 weights/workspace split.
#   MODE=pset8k  as-built module vs E3 module, the 44 P-set rows at --context 8192:
#                bitwise outputs, request time, PassBytes(8192) against GTT.
#   MODE=growth  both processes at --context 32768, which packs exactly as
#                24576 does (ordinary cap min(context, 24576)). As-built: the 44
#                rows, then the synthetic long row. E3, one process: the rows
#                whose official D3 count is at most 8,192 tokens (workspace
#                8,192 rows), one 11,165-token S-main row (workspace grows to
#                24,576 without a weight upload), all 44 rows again, then the
#                long row (workspace grows past 24,576; chunked feed-forward).
#                PassBytes against GTT at each capacity.
#   MODE=chunk   as-built vs E3 at --context 32768 on one synthetic row of about
#                27.6k tokens: the E3 feed-forward runs in 24,576-row chunks.
# Env: MODE, PROFILE (absolute D3 Q8 component profile), SKIP_ASBUILT=1 (optional).
# Writes $OUT/{asbuilt,e3}.{jsonl,events.json,stderr}; requests stay on compute.
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification; W=$Q/wp/e3
: "${MODE:?}" "${PROFILE:?}"
GUFO=/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo
PY=/etc/profiles/per-user/tom/bin/python3
unset GUFO_SDK_DIR REAX_TRACE_DIR
R=$OUT/req; mkdir -p "$R"
"$PY" -I - "$Q/data" "$R" "$W/run/e3_synth.py" <<'PYEOF'
import json, sys, importlib.util
data, R, synth = sys.argv[1:4]
off = {}
for l in open(data + "/pset.official.jsonl"):
    o = json.loads(l); off[o["id"]] = o
pset, small = [], []
for l in open(data + "/pset.requests.jsonl"):
    r = json.loads(l); o = dict(r["request"]); o["id"] = r["id"]
    pset.append(o)
    t = off.get(r["id"], {}).get("parts", {}).get("d3u", {}).get("tokens")
    if t is None or t <= 8192: small.append(o)
grow = []
for l in open(data + "/smain.requests.jsonl"):
    r = json.loads(l)
    if r["id"] == "22:POP909-chord-pitch-class:POP909:549:b":
        o = dict(r["request"]); o["id"] = r["id"]; grow.append(o)
spec = importlib.util.spec_from_file_location("e3_synth", synth)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
long = dict(m.request(750)); long["id"] = "synthetic-ledger-750"
for name, rows in (("pset", pset), ("small", small), ("grow", grow), ("long", [long])):
    with open(f"{R}/{name}.jsonl", "w") as f:
        for o in rows: f.write(json.dumps(o, ensure_ascii=False) + "\n")
print(f"requests: pset {len(pset)} small {len(small)} grow {len(grow)} long 1", file=sys.stderr)
PYEOF
run() { # tag extensions-dir context [driver args...]
  local tag=$1 ext=$2 ctx=$3; shift 3
  echo "$tag start $(date -u +%T) ext=$ext context=$ctx"
  GUFO_EXTENSIONS_DIR=$ext "$PY" -I "$W/run/e3_driver.py" --out "$OUT/$tag" "$@" -- \
    "$GUFO" decide --model "$PROFILE" --context "$ctx" --jsonl
  local rc=$?; echo "$tag rc=$rc $(date -u +%T)"; sleep 5; return $rc
}
RC=0
case "$MODE" in
  pset8k)
    [ "${SKIP_ASBUILT:-0}" = 1 ] || run asbuilt "$Q/ext" 8192 --phase pset="$R/pset.jsonl" || RC=1
    run e3 "$W/ext" 8192 --wait-load --phase pset="$R/pset.jsonl" || RC=1 ;;
  growth)
    [ "${SKIP_ASBUILT:-0}" = 1 ] || run asbuilt "$Q/ext" 32768 --phase pset="$R/pset.jsonl" \
      --phase long="$R/long.jsonl" || RC=1
    run e3 "$W/ext" 32768 --wait-load --phase small="$R/small.jsonl" \
      --phase grow="$R/grow.jsonl" --phase pset="$R/pset.jsonl" --phase long="$R/long.jsonl" || RC=1 ;;
  chunk)
    [ "${SKIP_ASBUILT:-0}" = 1 ] || run asbuilt "$Q/ext" 32768 --phase long="$R/long.jsonl" || RC=1
    run e3 "$W/ext" 32768 --wait-load --phase long="$R/long.jsonl" || RC=1 ;;
  *) echo "unknown MODE $MODE"; RC=2 ;;
esac
exit $RC
