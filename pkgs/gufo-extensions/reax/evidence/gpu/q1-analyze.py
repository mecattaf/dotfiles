#!/usr/bin/env python3
"""Q1 analysis helper: convert Torch reference outputs (results.jsonl of gemma_reference/karpo_reference/utopia_reference)
or native driver outputs to compare.py's row layout and run compare.py.

usage:
  q1-analyze.py WORK pub                         build WORK/cmp/published.jsonl from WORK/pset.official.jsonl
  q1-analyze.py WORK torch  RESULTS PART TAG     convert Torch RESULTS -> WORK/cmp/TAG.jsonl
  q1-analyze.py WORK native RESULTS PART TAG     convert native driver RESULTS -> WORK/cmp/TAG.jsonl
  q1-analyze.py WORK cmp NATIVE_TAG REF_TAG PRESET OUTTAG   compare.py (NATIVE_TAG vs REF_TAG) -> WORK/cmp/OUTTAG.{json,md}
"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TD = os.path.abspath(os.path.join(HERE, "../../../../../tests/reax-decision"))


def jl(p):
    return [json.loads(l) for l in open(p) if l.strip()]


def dist(a):
    return {"false": 1 - a["noul"], "true": a["noul"]} if a.get("type") == "noul" else dict(a["probabilities"])


def write(path, rows):
    with open(path, "w") as f:
        for i, (ans, pp, tok, part) in rows.items():
            prov = {"part_probabilities": pp}
            if tok is not None:
                prov["parts"] = {part: {"tokens": tok}}
            f.write(json.dumps({"id": i, "response": {"answers": ans, "provenance": prov}}) + "\n")


def main():
    W, cmd = sys.argv[1], sys.argv[2]
    os.makedirs(f"{W}/cmp", exist_ok=True)
    if cmd == "pub":
        with open(f"{W}/cmp/published.jsonl", "w") as f:
            for r in jl(f"{W}/pset.official.jsonl"):
                if r.get("part_probabilities"):
                    f.write(json.dumps({"id": r["id"], "response": {"answers": r["response"]["answers"], "provenance": {
                        "part_probabilities": r["part_probabilities"],
                        "parts": {p: {"tokens": v.get("tokens")} for p, v in (r.get("parts") or {}).items()}}}}) + "\n")
    elif cmd in ("torch", "native"):
        res, part, tag = sys.argv[3:6]
        rows = {}
        for r in jl(res):
            if cmd == "torch":
                ans = r.get("answers") or {}
                tok = r.get("tokens")
                if not ans:
                    continue
                rows[r["id"]] = (ans, {part: {q: dist(a) for q, a in ans.items()}}, tok, part)
            else:
                resp = r["response"]
                if not resp or "answers" not in resp:
                    continue
                pr = resp["provenance"]
                rows[r["id"]] = (resp["answers"], pr["part_probabilities"], pr["parts"][part]["tokens"], part)
        write(f"{W}/cmp/{tag}.jsonl", rows)
        print(tag, len(rows), "rows")
    elif cmd == "cmp":
        nat, ref, preset, out = sys.argv[3:7]
        extra = ["--published", f"{W}/cmp/published.jsonl"] if preset == "T3" else []
        p = subprocess.run([sys.executable, f"{TD}/compare.py", "--native", f"{W}/cmp/{nat}.jsonl", "--reference",
                            f"{W}/cmp/{ref}.jsonl", "--preset", preset, "--json-out", f"{W}/cmp/{out}.json",
                            "--md-out", f"{W}/cmp/{out}.md", *extra], capture_output=True, text=True)
        print(out, "exit", p.returncode)
        print(open(f"{W}/cmp/{out}.md").read())


main()
