#!/usr/bin/env python3
"""Compare native per-part token counts with the official ones (S2). stdlib only.
usage: token_parity.py --official a.jsonl [b.jsonl ...] --probe d3u=FILE karpo=FILE utopia=FILE --out receipt.json
Official per-part count: parts.<name>.tokens with status 'used'; an official 'unsupported' part must be a native error."""
import argparse, json, collections
ap = argparse.ArgumentParser()
ap.add_argument("--official", nargs="+", required=True)
ap.add_argument("--probe", nargs="+", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args()
off = {}
for p in a.official:
    for l in open(p):
        r = json.loads(l)
        if r.get("parts"): off[r["id"]] = r["parts"]
rep = {"rows": 0, "parts": {}}
for spec in a.probe:
    name, path = spec.split("=")
    c = collections.Counter(); mism = []
    for l in open(path):
        r = json.loads(l); o = off.get(r["id"])
        if o is None: continue
        o = o[name]; c["rows"] += 1
        if o["status"] == "used":
            if "tokens" in r and r["tokens"] == o["tokens"]: c["equal"] += 1
            else:
                c["mismatch"] += 1
                mism.append({"id": r["id"], "official": o["tokens"], "native": r.get("tokens", r.get("error", "")[:120])})
        else:
            if "error" in r: c["unsupported_agree"] += 1
            else: c["unsupported_disagree"] += 1; mism.append({"id": r["id"], "official": "unsupported", "native": r.get("tokens")})
    rep["parts"][name] = dict(c, mismatches=mism[:50], mismatch_total=len(mism))
    rep["rows"] = max(rep["rows"], c["rows"])
json.dump(rep, open(a.out, "w"), indent=1)
print(json.dumps({k: {x: y for x, y in v.items() if x != "mismatches"} for k, v in rep["parts"].items()}, indent=1))
