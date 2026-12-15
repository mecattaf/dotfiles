#!/usr/bin/env python3
"""E1: bitwise comparison of component part probabilities against as-built runs.

usage: e1_compare.py --member M --run results.jsonl [--stderr gufo.stderr]
                     --ref ref_results.jsonl [--ref more.jsonl ...] [--out summary.json]

--run is an e1_driver.py output ({seq, id, wall_s, t0, t1, gtt_before, gtt_after,
response}); --ref files are decide_driver.py outputs ({id, wall_s, response}).
Two probabilities are equal only if their JSON numbers parse to the same double
(both sides print round-trip digits). Rows repeated in --run (capacity growth)
are also compared with their earlier occurrence. Stdlib only; run with -I.
"""
import argparse, json, statistics, sys


def parts(resp, member):
    pp = (resp or {}).get("provenance", {}).get("part_probabilities", {})
    return pp.get(member)


def flat(d):
    return {(q, o): p for q, opts in d.items() for o, p in opts.items()}


def diff(a, b):
    fa, fb = flat(a), flat(b)
    if fa.keys() != fb.keys():
        return None, len(fa.keys() ^ fb.keys())
    worst = max((abs(fa[k] - fb[k]) for k in fa), default=0.0)
    return worst, sum(1 for k in fa if fa[k] != fb[k])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--member", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--ref", action="append", default=[])
    ap.add_argument("--stderr")
    ap.add_argument("--out")
    a = ap.parse_args()
    run = [json.loads(l) for l in open(a.run) if l.strip()]
    refs = {}
    for path in a.ref:
        for l in open(path):
            if l.strip():
                r = json.loads(l)
                refs.setdefault(r["id"], r)
    rows, first = [], {}
    for r in run:
        mine = parts(r["response"], a.member)
        resident = (r["response"] or {}).get("provenance", {}).get("resident")
        tokens = (r["response"] or {}).get("provenance", {}).get("parts", {}).get(a.member, {}).get("tokens")
        row = {"seq": r["seq"], "id": r["id"], "tokens": tokens, "wall_s": r["wall_s"],
               "gtt_before": r.get("gtt_before"), "gtt_after": r.get("gtt_after"),
               "t0": r.get("t0"), "t1": r.get("t1"), "resident": resident,
               "error": (r["response"] or {}).get("error") if mine is None else None}
        ref = refs.get(r["id"])
        if ref is not None and mine is not None:
            theirs = parts(ref["response"], a.member)
            if theirs is not None:
                worst, n = diff(mine, theirs)
                row["vs_ref"] = {"bitwise": n == 0 and worst == 0.0, "values_differing": n,
                                 "max_abs": worst, "ref_wall_s": ref["wall_s"]}
        if r["id"] in first and mine is not None:
            worst, n = diff(mine, first[r["id"]])
            row["vs_earlier_in_run"] = {"bitwise": n == 0 and worst == 0.0, "values_differing": n,
                                        "max_abs": worst}
        if mine is not None:
            first.setdefault(r["id"], mine)
        rows.append(row)
    compared = [x for x in rows if "vs_ref" in x]
    repeats = [x for x in rows if "vs_earlier_in_run" in x]
    walls = [x["wall_s"] for x in rows]
    summary = {
        "member": a.member, "run": a.run, "refs": a.ref, "requests": len(rows),
        "errors": sum(1 for x in rows if x["error"] is not None),
        "compared_with_ref": len(compared),
        "bitwise_equal_with_ref": sum(1 for x in compared if x["vs_ref"]["bitwise"]),
        "repeats": len(repeats),
        "bitwise_equal_repeats": sum(1 for x in repeats if x["vs_earlier_in_run"]["bitwise"]),
        "mean_wall_s_excluding_first": statistics.mean(walls[1:]) if len(walls) > 1 else None,
        "first_wall_s": walls[0] if walls else None,
        "rows": rows,
    }
    if compared:
        rw = [x["vs_ref"]["ref_wall_s"] for x in rows if "vs_ref" in x]
        summary["ref_mean_wall_s_excluding_first"] = statistics.mean(rw[1:]) if len(rw) > 1 else None
    if a.stderr:
        lines = open(a.stderr, errors="replace").read().splitlines()
        summary["weights_upload_log_lines"] = [l for l in lines if "gemma weights uploaded" in l]
        summary["workspace_log_lines"] = [l for l in lines if "gemma pass workspace reserved" in l]
    text = json.dumps(summary, indent=1)
    if a.out:
        open(a.out, "w").write(text + "\n")
    brief = {k: v for k, v in summary.items() if k != "rows"}
    print(json.dumps(brief, indent=1))
    bad = summary["bitwise_equal_with_ref"] != summary["compared_with_ref"] or \
        summary["bitwise_equal_repeats"] != summary["repeats"] or summary["errors"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
