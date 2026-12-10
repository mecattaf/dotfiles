#!/usr/bin/env python3
"""E5 integration checks over e5_driver.py result files. CPU only, stdlib only.

  parts    --a A.jsonl --b B.jsonl --part NAME [--ids IDS.jsonl]
           Per-part calibrated probabilities of member NAME in A against B,
           row by row, option by option: bitwise (the parsed doubles are equal)
           plus max and mean |dp|. A and B are component or ensemble results;
           both carry provenance.part_probabilities[NAME].
  mix      --ensemble E.jsonl --utopia U.jsonl --karpo K.jsonl --d3u D.jsonl
           --requests R.jsonl --probe reax_core_probe
           The ensemble's answers against the offline mix of the three
           component runs through the same C++ Mix (tools/core_probe.cpp).
Each prints one JSON object; exit 1 when a bitwise check fails (parts with
--allow-different only reports).
"""
import argparse, json, subprocess, sys


def load(path):
    rows = {}
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            rows[r["id"]] = r
    return rows


def part(row, name):
    resp = row.get("response") or {}
    if "error" in resp:
        raise ValueError(f"{row['id']}: {resp['error']}")
    return resp["provenance"]["part_probabilities"][name]


def cmd_parts(a):
    A, B = load(a.a), load(a.b)
    ids = [json.loads(l)["id"] for l in open(a.ids)] if a.ids else [i for i in A if i in B]
    values = equal_rows = 0
    diffs, different, missing = [], [], []
    for i in ids:
        if i not in A or i not in B:
            missing.append(i)
            continue
        pa, pb = part(A[i], a.part), part(B[i], a.part)
        same = True
        if set(pa) != set(pb):
            same = False
        for q in pa:
            if q not in pb or set(pa[q]) != set(pb[q]):
                same = False
                continue
            for k, v in pa[q].items():
                w = pb[q][k]
                values += 1
                diffs.append(abs(v - w))
                if v != w:
                    same = False
        equal_rows += same
        if not same:
            different.append(i)
    out = {"check": "parts", "part": a.part, "a": a.a, "b": a.b, "rows": len(ids),
           "rows_bitwise_equal": equal_rows, "rows_different": different[:20],
           "rows_missing": missing, "values": values,
           "max_abs_dp": max(diffs) if diffs else None,
           "mean_abs_dp": sum(diffs) / len(diffs) if diffs else None,
           "bitwise": bool(ids) and equal_rows == len(ids) and not missing}
    print(json.dumps(out))
    return 0 if out["bitwise"] or a.allow_different else 1


def cmd_mix(a):
    E = load(a.ensemble)
    P = {"utopia": load(a.utopia), "karpo": load(a.karpo), "d3u": load(a.d3u)}
    reqs = {}
    with open(a.requests) as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                reqs[r["id"]] = r["request"]
    ids = [i for i in E if all(i in P[n] for n in P)]
    cases = []
    for i in ids:
        cases.append({"request": reqs[i], "parts": [
            {"name": n, "weight": 1.0, "distributions": part(P[n][i], n)}
            for n in ("utopia", "karpo", "d3u")]})
    proc = subprocess.run([a.probe], input="".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases),
                          text=True, capture_output=True, check=True)
    lines = proc.stdout.splitlines()
    assert len(lines) == len(cases)
    equal, different, maxd = 0, [], 0.0
    for i, line in zip(ids, lines):
        want = json.loads(line)["answers"]
        got = E[i]["response"]["answers"]
        if want == got:
            equal += 1
        else:
            different.append(i)
        for q, ans in want.items():
            for field in ("score", "noul"):
                if field in ans and q in got and field in got[q]:
                    maxd = max(maxd, abs(ans[field] - got[q][field]))
            for k, v in ans.get("probabilities", {}).items():
                w = got.get(q, {}).get("probabilities", {}).get(k)
                if w is not None:
                    maxd = max(maxd, abs(v - w))
    coverage = sorted({E[i]["response"]["provenance"]["coverage"] for i in ids})
    out = {"check": "mix", "ensemble": a.ensemble, "rows": len(ids), "rows_bitwise_equal": equal,
           "rows_different": different[:20], "max_abs_diff": maxd, "coverage": coverage,
           "bitwise": bool(ids) and equal == len(ids) and len(ids) == len(E)}
    print(json.dumps(out))
    return 0 if out["bitwise"] else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("parts")
    p.add_argument("--a", required=True); p.add_argument("--b", required=True)
    p.add_argument("--part", required=True); p.add_argument("--ids")
    p.add_argument("--allow-different", action="store_true")
    m = sub.add_parser("mix")
    for n in ("ensemble", "utopia", "karpo", "d3u", "requests", "probe"):
        m.add_argument("--" + n, required=True)
    a = ap.parse_args()
    return cmd_parts(a) if a.cmd == "parts" else cmd_mix(a)


if __name__ == "__main__":
    sys.exit(main())
