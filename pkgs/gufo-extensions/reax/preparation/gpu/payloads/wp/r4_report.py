#!/usr/bin/env python3
"""R4: shared-prefix reuse against the per-question passes, row by row.

usage: r4_report.py --member M --run reuse.jsonl [--run more.jsonl ...]
                    --ref per_question.jsonl [--ref ...] [--same-job expand.jsonl ...]
                    [--requests reqs.jsonl ...] [--out summary.json]

--run: e1_driver.py outputs with shared-prefix reuse on. --ref: per-question
outputs (as-built, E1/E5 module or Expand path) of the same requests. --same-job:
per-question outputs from the same kit job, for timing. Probabilities are equal
only if their JSON numbers parse to the same double. Reports bitwise counts,
max |dp|, per-part mean |dp| and argmax flips (T3 quantities), and per-row
wall-time speedups (same job and against the reference run). Stdlib; run -I.
"""
import argparse, json, statistics, sys


def load(paths):
    out = {}
    for p in paths:
        for l in open(p):
            if l.strip():
                r = json.loads(l)
                out.setdefault(r["id"], r)
    return out


def parts(r, member):
    return ((r.get("response") or {}).get("provenance") or {}).get("part_probabilities", {}).get(member)


def pick(answer):
    """The mixed answer's decision: its choice (or choices). Probabilities and
    continuous values (a noul answer's number) are not decisions; the part
    probabilities' |dp| already covers them."""
    if not isinstance(answer, dict):
        return json.dumps(answer, sort_keys=True)
    return json.dumps({k: v for k, v in answer.items()
                       if k not in ("probabilities", "probability", "score", "scores") and not isinstance(v, float)},
                      sort_keys=True)


def tokens(r, member):
    return ((r.get("response") or {}).get("provenance") or {}).get("parts", {}).get(member, {}).get("tokens")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--member", required=True)
    ap.add_argument("--run", action="append", default=[])
    ap.add_argument("--ref", action="append", default=[])
    ap.add_argument("--same-job", action="append", default=[])
    ap.add_argument("--requests", action="append", default=[])
    ap.add_argument("--out")
    a = ap.parse_args()
    run, ref, same = load(a.run), load(a.ref), load(a.same_job)
    nq = {}
    for p in a.requests:
        for l in open(p):
            if l.strip():
                r = json.loads(l)
                nq[r["id"]] = len(r["request"]["questions"])
    rows = []
    dps, flips, units = [], 0, 0
    for rid, r in run.items():
        mine = parts(r, a.member)
        row = {"id": rid, "questions": nq.get(rid, len(mine) if mine else None),
               "tokens": tokens(r, a.member), "wall_s": r["wall_s"]}
        if mine is None:
            row["error"] = (r.get("response") or {}).get("error") or "no part probabilities"
            rows.append(row); continue
        theirs = parts(ref[rid], a.member) if rid in ref else None
        if theirs is not None:
            fa = {(q, o): p for q, d in mine.items() for o, p in d.items()}
            fb = {(q, o): p for q, d in theirs.items() for o, p in d.items()}
            if fa.keys() != fb.keys():
                row["vs_ref"] = {"keys_differ": True}
            else:
                diff = [abs(fa[k] - fb[k]) for k in fa]
                dps.extend(diff)
                f = 0
                for q in mine:
                    units += 1
                    if max(mine[q], key=mine[q].get) != max(theirs[q], key=theirs[q].get):
                        f += 1
                flips += f
                aa = ((r.get("response") or {}).get("answers") or {})
                ab = ((ref[rid].get("response") or {}).get("answers") or {})
                row["vs_ref"] = {"bitwise": all(fa[k] == fb[k] for k in fa),
                                 "values_differing": sum(1 for k in fa if fa[k] != fb[k]),
                                 "values": len(diff), "sum_abs": sum(diff),
                                 "max_abs": max(diff, default=0.0), "flips": f,
                                 "answers": len(ab),
                                 "answers_agree": sum(1 for q in ab if pick(aa.get(q)) == pick(ab[q])),
                                 "ref_wall_s": ref[rid]["wall_s"],
                                 "speedup_vs_ref_run": round(ref[rid]["wall_s"] / r["wall_s"], 3)}
        if rid in same:
            row["same_job_per_question_wall_s"] = same[rid]["wall_s"]
            row["speedup_same_job"] = round(same[rid]["wall_s"] / r["wall_s"], 3)
            sp = parts(same[rid], a.member)
            if sp is not None:
                row["same_job_bitwise"] = sp == mine
        rows.append(row)
    cmp_rows = [x for x in rows if "vs_ref" in x and "bitwise" in x["vs_ref"]]
    multi = [x for x in cmp_rows if (x["questions"] or 0) >= 2]
    four = [x for x in rows if (x["questions"] or 0) >= 4 and "vs_ref" in x and "speedup_vs_ref_run" in x["vs_ref"]]
    summary = {
        "member": a.member, "runs": a.run, "refs": a.ref, "same_job": a.same_job,
        "rows": len(rows), "errors": sum(1 for x in rows if "error" in x),
        "compared": len(cmp_rows), "bitwise_equal": sum(1 for x in cmp_rows if x["vs_ref"]["bitwise"]),
        "multi_question_compared": len(multi),
        "multi_question_bitwise": sum(1 for x in multi if x["vs_ref"]["bitwise"]),
        "values_compared": len(dps), "max_abs_dp": max(dps, default=None),
        "mean_abs_dp": statistics.mean(dps) if dps else None,
        "question_units": units, "argmax_flips": flips,
        "mixed_answers": sum(x["vs_ref"]["answers"] for x in cmp_rows),
        "mixed_answers_agree": sum(x["vs_ref"]["answers_agree"] for x in cmp_rows),
        "rows_4plus_questions_with_ref_timing": len(four),
        "speedup_vs_ref_run_4plus": {
            "median": statistics.median([x["vs_ref"]["speedup_vs_ref_run"] for x in four]) if four else None,
            "min": min([x["vs_ref"]["speedup_vs_ref_run"] for x in four], default=None),
            "wall_s_sum_reuse": round(sum(x["wall_s"] for x in four), 2),
            "wall_s_sum_ref": round(sum(x["vs_ref"]["ref_wall_s"] for x in four), 2)},
        "same_job_rows": [x for x in rows if "speedup_same_job" in x],
        "rows_detail": rows,
    }
    text = json.dumps(summary, indent=1)
    if a.out:
        open(a.out, "w").write(text + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("rows_detail",)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
