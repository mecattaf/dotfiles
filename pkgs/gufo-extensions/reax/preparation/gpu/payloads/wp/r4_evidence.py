#!/usr/bin/env python3
"""R4: fold r4_report.py summaries into evidence/gpu/r4-prefix-reuse.json figures.

usage: r4_evidence.py --report member=summary.json [--report ...]
                      [--single-pass member=synth_results.jsonl] --out evidence.json

Per member: bitwise counts, T3 quantities (mean and max |dp| of the part
probabilities, argmax flips, mixed-answer agreement) over the multi-question
rows, per-row speedups of rows with 4+ questions against the per-question
reference run, and the reuse wall time over one single-question pass of the
same token count (piecewise-linear in the single-pass rows' tokens; rows
outside their token range are not judged). Stdlib; run -I.
"""
import argparse, json, statistics, sys

T3 = {"mean_abs_dp": 0.002, "max_abs_dp": 0.08, "flip_rate": 0.005, "mixed_agreement": 0.995}


def single_pass(path, member):
    pts = []
    for l in open(path):
        if l.strip():
            r = json.loads(l)
            prov = (r.get("response") or {}).get("provenance") or {}
            t = prov.get("parts", {}).get(member, {}).get("tokens")
            if t and len(prov.get("part_probabilities", {}).get(member) or {}) == 1:
                pts.append((t, r["wall_s"]))
    return sorted(pts)


def interp(pts, n):
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= n <= x1:
            return y0 + (y1 - y0) * (n - x0) / (x1 - x0)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="append", default=[])
    ap.add_argument("--single-pass", action="append", default=[])
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    members = {}
    for spec in a.report:
        m, p = spec.split("=", 1)
        members.setdefault(m, {"reports": [], "rows": []})
        s = json.load(open(p))
        members[m]["reports"].append(p)
        members[m]["rows"].extend(s["rows_detail"])
    sp = {m: single_pass(p, m) for m, p in (x.split("=", 1) for x in a.single_pass)}
    out = {"t3": T3, "members": {}}
    for m, d in members.items():
        seen, rows = set(), []
        for x in d["rows"]:
            if x["id"] not in seen and "bitwise" in x.get("vs_ref", {}):
                seen.add(x["id"]); rows.append(x)
        multi = [x for x in rows if (x["questions"] or 0) >= 2]
        vals = sum(x["vs_ref"]["values"] for x in multi)
        units = sum(x["questions"] for x in multi)
        flips = sum(x["vs_ref"]["flips"] for x in multi)
        ans = sum(x["vs_ref"]["answers"] for x in multi)
        agree = sum(x["vs_ref"]["answers_agree"] for x in multi)
        t3 = {"rows": len(multi), "values": vals,
              "mean_abs_dp": sum(x["vs_ref"]["sum_abs"] for x in multi) / vals if vals else None,
              "max_abs_dp": max((x["vs_ref"]["max_abs"] for x in multi), default=None),
              "question_units": units, "argmax_flips": flips,
              "flip_rate": flips / units if units else None,
              "mixed_answers": ans, "mixed_answers_agree": agree,
              "mixed_agreement": agree / ans if ans else None}
        t3["within_t3"] = (t3["mean_abs_dp"] is not None and t3["mean_abs_dp"] <= T3["mean_abs_dp"]
                           and t3["max_abs_dp"] <= T3["max_abs_dp"] and t3["flip_rate"] <= T3["flip_rate"]
                           and (t3["mixed_agreement"] is None or t3["mixed_agreement"] >= T3["mixed_agreement"]))
        four = [x for x in multi if x["questions"] >= 4 and "speedup_vs_ref_run" in x["vs_ref"]]
        pts = sp.get(m, [])
        per_row, ratios = [], []
        for x in sorted(four, key=lambda x: (x["questions"], x["tokens"] or 0)):
            one = interp(pts, x["tokens"]) if pts and x["tokens"] else None
            e = {"id": x["id"], "questions": x["questions"], "tokens": x["tokens"],
                 "reuse_wall_s": x["wall_s"], "per_question_wall_s": x["vs_ref"]["ref_wall_s"],
                 "speedup": x["vs_ref"]["speedup_vs_ref_run"], "bitwise": x["vs_ref"]["bitwise"],
                 "max_abs_dp": x["vs_ref"]["max_abs"]}
            if one:
                e["single_pass_wall_s"] = round(one, 3)
                e["over_single_pass"] = round(x["wall_s"] / one, 3)
                ratios.append(e["over_single_pass"])
            per_row.append(e)
        sps = [e["speedup"] for e in per_row]
        out["members"][m] = {
            "reports": d["reports"],
            "rows_compared": len(rows), "rows_bitwise": sum(1 for x in rows if x["vs_ref"]["bitwise"]),
            "multi_rows": len(multi), "multi_rows_bitwise": sum(1 for x in multi if x["vs_ref"]["bitwise"]),
            "t3": t3,
            "rows_4plus": len(per_row),
            "speedup_4plus": {"median": statistics.median(sps) if sps else None, "min": min(sps, default=None),
                              "max": max(sps, default=None),
                              "rows_at_least_2x": sum(1 for v in sps if v >= 2.0),
                              "wall_s_sum_reuse": round(sum(e["reuse_wall_s"] for e in per_row), 2),
                              "wall_s_sum_per_question": round(sum(e["per_question_wall_s"] for e in per_row), 2)},
            "single_pass_points": pts,
            "over_single_pass": {"rows_judged": len(ratios),
                                 "median": statistics.median(ratios) if ratios else None,
                                 "max": max(ratios, default=None),
                                 "rows_at_most_1_1": sum(1 for v in ratios if v <= 1.1)},
            "rows_4plus_detail": per_row,
        }
    open(a.out, "w").write(json.dumps(out, indent=1) + "\n")
    print(json.dumps({m: {k: v for k, v in d.items() if k not in ("rows_4plus_detail", "reports")}
                      for m, d in out["members"].items()}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
