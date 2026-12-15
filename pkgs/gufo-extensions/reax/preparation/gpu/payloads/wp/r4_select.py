#!/usr/bin/env python3
"""R4: request lists for the shared-prefix GPU checks (benchmark text stays on compute).

Reads the frozen S-main 344 prefix and the G2b Utopia Q8 reference (for the
published token count per row) and writes {id, request} JSONL files under
--out: smain-multi-light (2+ questions, < 3000 tokens), smain-multi-mid
(3000-5999), smain-multi-heavy (6000+), smain-ab-u (Expand timing subset),
smain-ab-k (Karpo both-modes subset: 20 rows with 4+ questions, < 3000 tokens).
usage: python3 -I r4_select.py --q /tmp/reax-gpu-qualification --out <dir>
"""
import argparse, json, os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--q", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    reqs = [json.loads(l) for l in open(a.q + "/data/smain344.requests.jsonl") if l.strip()]
    ref = {}
    for l in open(a.q + "/refs/native-smain-utopia-utopia-q8/results.jsonl"):
        if l.strip():
            r = json.loads(l)
            ref[r["id"]] = r
    rows = []
    for r in reqs:
        nq = len(r["request"]["questions"])
        rr = ref.get(r["id"])
        if nq < 2 or rr is None:
            continue
        tok = rr["response"]["provenance"]["parts"]["utopia"]["tokens"]
        rows.append({"id": r["id"], "nq": nq, "tokens": tok, "wall": rr["wall_s"], "request": r["request"]})
    os.makedirs(a.out, exist_ok=True)

    def write(name, sel):
        with open(os.path.join(a.out, name + ".jsonl"), "w") as f:
            for x in sel:
                f.write(json.dumps({"id": x["id"], "request": x["request"]}, ensure_ascii=False) + "\n")
        return {"rows": len(sel), "questions": sum(x["nq"] for x in sel),
                "tokens": sum(x["tokens"] for x in sel), "g2b_wall_s": round(sum(x["wall"] for x in sel), 2)}

    light = [x for x in rows if x["tokens"] < 3000]
    mid = [x for x in rows if 3000 <= x["tokens"] < 6000]
    heavy = [x for x in rows if x["tokens"] >= 6000]
    ab_u = [x for x in light if 4 <= x["nq"]][:10]
    ab_k = [x for x in light if 4 <= x["nq"]][:20]
    summary = {k: write(k, v) for k, v in [("smain-multi-light", light), ("smain-multi-mid", mid),
                                          ("smain-multi-heavy", heavy), ("smain-ab-u", ab_u),
                                          ("smain-ab-k", ab_k)]}
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
