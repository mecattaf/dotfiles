#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare native REAX outputs with a reference run (stdlib only).

Inputs are JSONL files. A row may be a published result row
(``run_id``, ``dataset``, ``response.answers``, ``raw_output.part_probabilities``,
``raw_output.parts[p].tokens``) or a native driver row (``id``,
``response.answers``, ``response.provenance.{part_probabilities,parts}``) or the
bare Gufo response. Rows are matched by ``run_id``/``id``; rows only on one side
are counted, never silently dropped.

Metrics are computed per scope: ``mixed`` and each part present in both runs.
A unit is one (row, question) distribution. |dp| is pooled over every option
probability of every unit (choice/score: the option vector; noul: [1-p, p]).
Flips are argmax disagreements (lexical tie-break as the official engine);
they are bucketed by the reference's top-1 minus top-2 margin.

Presets T1/T2/T3 (thresholds fixed by the qualification plan; do not loosen):
  T1 native 16-bit vs Torch BF16, per member part.
  T2 native vs published release arithmetic.
  T3 Q8 candidate vs native reference (plus agreement with --published).
Exit status: 0 all evaluated checks pass, 1 a check failed, 2 bad input.
"""
import argparse
import gzip
import json
import math
import sys

BUCKETS = (("<0.05", 0.05), ("<0.10", 0.10), ("<0.20", 0.20), (">=0.20", float("inf")))
EPS = 1e-12
PARTS = ("utopia", "karpo", "d3u")

PRESETS = {
    "T1": {"doc": "native 16-bit vs official-code Torch BF16, per member",
           "part": {"mean": 0.003, "p99": 0.03, "max": 0.12, "flips_max": 1, "flip_margin_below": 0.10}},
    "T2": {"doc": "native vs published release arithmetic",
           "part": {"mean": {"utopia": 0.005, "d3u": 0.005, "karpo": 0.010}, "flip_rate": 0.015},
           "mixed": {"agreement": 0.99, "mean": 0.004}},
    "T3": {"doc": "Q8 vs native reference",
           "part": {"mean": 0.002, "max": 0.08, "flip_rate": 0.005},
           "mixed": {"agreement": 0.995},
           "published_agreement_margin": 0.003},
}


# ------------------------------------------------------------------------------------------------ loading
def _open(path):
    return gzip.open(path, "rt", encoding="utf-8") if str(path).endswith(".gz") else open(path, encoding="utf-8")


def normalize_row(line):
    """-> dict(id, group, answers, parts{p:{qid:{k:p}}}, tokens{p:int}) or None when the row has no answer."""
    rid = line.get("run_id", line.get("id"))
    resp = line.get("response", line)
    if not isinstance(resp, dict):
        return None
    answers = resp.get("answers")
    prov = resp.get("provenance") or line.get("provenance") or line.get("raw_output") or {}
    if rid is None or not isinstance(answers, dict):
        return None
    parts = prov.get("part_probabilities") or {}
    tokens = {}
    for name, info in (prov.get("parts") or {}).items():
        if isinstance(info, dict) and isinstance(info.get("tokens"), int):
            tokens[name] = info["tokens"]
    group = line.get("dataset") or line.get("track") or line.get("group") or "all"
    return {"id": str(rid), "group": group, "answers": answers, "parts": parts, "tokens": tokens}


def load_run(path):
    rows, skipped = {}, 0
    with _open(path) as f:
        for text in f:
            if not text.strip():
                continue
            row = normalize_row(json.loads(text))
            if row is None:
                skipped += 1
            else:
                rows[row["id"]] = row
    return rows, skipped


# ------------------------------------------------------------------------------------------------ statistics
def wilson(k, n, z=1.959963984540054):
    if n == 0:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - h), min(1.0, c + h)]


def percentile(sorted_values, q):
    if not sorted_values:
        return None
    i = min(len(sorted_values) - 1, max(0, math.ceil(q * len(sorted_values)) - 1))
    return sorted_values[i]


def vector(question_answer, dist=None):
    """-> (keys, probs, kind). dist overrides for part distributions (always {key:p})."""
    if dist is not None:
        keys = list(dist)
        return keys, [float(dist[k]) for k in keys]
    if question_answer.get("type") == "noul":
        p = float(question_answer["noul"])
        return ["false", "true"], [1 - p, p]
    d = question_answer["probabilities"]
    keys = list(d)
    return keys, [float(d[k]) for k in keys]


def argmax_lexical(keys, probs):
    best = None
    for k, p in sorted(zip(keys, probs)):
        if best is None or p > best[1]:
            best = (k, p)
    return best[0]


def top_margin(probs):
    s = sorted(probs, reverse=True)
    return s[0] - s[1] if len(s) > 1 else 1.0


def bucket_of(margin):
    for name, hi in BUCKETS:
        if margin < hi:
            return name
    return BUCKETS[-1][0]


class Scope:
    def __init__(self):
        self.diffs = []
        self.units = 0
        self.flips = 0
        self.flip_buckets = {b: 0 for b, _ in BUCKETS}
        self.unit_buckets = {b: 0 for b, _ in BUCKETS}
        self.flip_examples = []
        self.kl_sum = 0.0
        self.unit_max_sum = 0.0
        self.score_deltas = []
        self.flip_margins = []
        self.groups = {}

    def add(self, rid, qid, group, ref_keys, ref_p, nat_keys, nat_p, qtype):
        order = {k: i for i, k in enumerate(nat_keys)}
        if set(ref_keys) != set(nat_keys):
            raise ValueError("option keys differ for %s/%s" % (rid, qid))
        nat_p = [nat_p[order[k]] for k in ref_keys]
        nat_keys = ref_keys
        d = [abs(a - b) for a, b in zip(ref_p, nat_p)]
        self.diffs.extend(d)
        self.unit_max_sum += max(d)
        self.units += 1
        self.kl_sum += sum(r * math.log(max(r, EPS) / max(n, EPS)) for r, n in zip(ref_p, nat_p) if r > 0)
        margin = top_margin(ref_p)
        b = bucket_of(margin)
        self.unit_buckets[b] += 1
        flip = argmax_lexical(ref_keys, ref_p) != argmax_lexical(nat_keys, nat_p)
        g = self.groups.setdefault(group, {"units": 0, "flips": 0, "sum_dp": 0.0, "n_dp": 0})
        g["units"] += 1
        g["sum_dp"] += sum(d)
        g["n_dp"] += len(d)
        if flip:
            self.flips += 1
            g["flips"] += 1
            self.flip_buckets[b] += 1
            self.flip_margins.append(margin)
            if len(self.flip_examples) < 20:
                self.flip_examples.append({"id": rid, "question": qid, "reference_margin": margin})
        if qtype == "score":
            ordered = sorted(range(len(ref_keys)), key=lambda i: int(ref_keys[i]))
            er = sum(int(ref_keys[i]) * ref_p[i] for i in ordered)
            en = sum(int(ref_keys[i]) * nat_p[i] for i in ordered)
            self.score_deltas.append(abs(er - en))

    def summary(self):
        s = sorted(self.diffs)
        n = self.units
        agree = n - self.flips
        out = {
            "units": n,
            "abs_dp": {"mean": (sum(s) / len(s)) if s else None, "p99": percentile(s, 0.99),
                       "max": s[-1] if s else None},
            "mean_unit_max_dp": (self.unit_max_sum / n) if n else None,
            "mean_kl_ref_to_native": (self.kl_sum / n) if n else None,
            "argmax_agreement": (agree / n) if n else None,
            "argmax_agreement_wilson95": wilson(agree, n),
            "flips": self.flips,
            "flip_rate": (self.flips / n) if n else None,
            "flip_rate_wilson95": wilson(self.flips, n),
            "flips_by_reference_margin": dict(self.flip_buckets),
            "units_by_reference_margin": dict(self.unit_buckets),
            "max_flip_reference_margin": max(self.flip_margins) if self.flip_margins else None,
            "score_expectation_delta": {"n": len(self.score_deltas),
                                        "mean": (sum(self.score_deltas) / len(self.score_deltas)) if self.score_deltas else None,
                                        "max": max(self.score_deltas) if self.score_deltas else None},
            "flip_examples": self.flip_examples,
            "per_benchmark": {g: {"units": v["units"], "flips": v["flips"],
                                  "agreement": 1 - v["flips"] / v["units"],
                                  "mean_abs_dp": v["sum_dp"] / v["n_dp"]} for g, v in sorted(self.groups.items())},
        }
        return out


def compare(nat_rows, ref_rows):
    ids = [i for i in ref_rows if i in nat_rows]
    scopes = {"mixed": Scope()}
    tokens = {}
    structural = []
    for rid in ids:
        n, r = nat_rows[rid], ref_rows[rid]
        group = r["group"] if r["group"] != "all" else n["group"]
        if set(n["answers"]) != set(r["answers"]):
            structural.append({"id": rid, "problem": "question ids differ"})
            continue
        for qid, ra in r["answers"].items():
            na = n["answers"][qid]
            if na.get("type") != ra.get("type"):
                structural.append({"id": rid, "problem": "type differs for " + qid})
                continue
            rk, rp = vector(ra)
            nk, np_ = vector(na)
            try:
                scopes["mixed"].add(rid, qid, group, rk, rp, nk, np_, ra["type"])
            except ValueError as e:
                structural.append({"id": rid, "problem": str(e)})
        for part in sorted(set(n["parts"]) & set(r["parts"])):
            sc = scopes.setdefault(part, Scope())
            for qid, rd in r["parts"][part].items():
                nd = n["parts"][part].get(qid)
                if nd is None:
                    structural.append({"id": rid, "problem": "part %s lacks %s" % (part, qid)})
                    continue
                rk, rp = vector(None, rd)
                nk, np_ = vector(None, nd)
                try:
                    sc.add(rid, qid, group, rk, rp, nk, np_, r["answers"][qid]["type"])
                except ValueError as e:
                    structural.append({"id": rid, "problem": str(e)})
        for part in sorted(set(n["tokens"]) & set(r["tokens"])):
            t = tokens.setdefault(part, {"rows": 0, "equal": 0, "mismatch_examples": []})
            t["rows"] += 1
            if n["tokens"][part] == r["tokens"][part]:
                t["equal"] += 1
            elif len(t["mismatch_examples"]) < 20:
                t["mismatch_examples"].append({"id": rid, "native": n["tokens"][part], "reference": r["tokens"][part]})
    res = {"rows_compared": len(ids), "rows_native_only": len(set(nat_rows) - set(ref_rows)),
           "rows_reference_only": len(set(ref_rows) - set(nat_rows)), "structural_problems": structural[:50],
           "structural_problem_count": len(structural),
           "scopes": {name: sc.summary() for name, sc in scopes.items()},
           "token_counts": {p: dict(v, equal_fraction=v["equal"] / v["rows"]) for p, v in tokens.items()}}
    return res


def agreement_with(rows_a, rows_b):
    """Mixed argmax agreement of two runs restricted to their common ids."""
    sc = Scope()
    for rid in rows_b:
        if rid not in rows_a:
            continue
        for qid, ra in rows_b[rid]["answers"].items():
            na = rows_a[rid]["answers"].get(qid)
            if not na or na.get("type") != ra.get("type"):
                continue
            rk, rp = vector(ra)
            nk, np_ = vector(na)
            sc.add(rid, qid, "all", rk, rp, nk, np_, ra["type"])
    return (sc.units - sc.flips) / sc.units if sc.units else None, sc.units


# ------------------------------------------------------------------------------------------------ presets
def check(name, ok, value, limit, rule):
    return {"check": name, "status": "pass" if ok else "fail", "value": value, "limit": limit, "rule": rule}


def skipped(name, why):
    return {"check": name, "status": "not_evaluated", "value": None, "limit": None, "rule": why}


def evaluate_preset(preset, result, native_vs_published=None, reference_vs_published=None, d3_state_once=None):
    cfg = PRESETS[preset]
    out = []
    scopes = result["scopes"]
    for part in PARTS:
        s = scopes.get(part)
        if s is None:
            out.append(skipped(part + ": all", "part absent from both runs"))
            continue
        a = s["abs_dp"]
        pc = cfg["part"]
        lim = pc["mean"][part] if isinstance(pc["mean"], dict) else pc["mean"]
        out.append(check(part + ": mean |dp|", a["mean"] <= lim, a["mean"], lim, "<="))
        if "p99" in pc:
            out.append(check(part + ": p99 |dp|", a["p99"] <= pc["p99"], a["p99"], pc["p99"], "<="))
        if "max" in pc:
            out.append(check(part + ": max |dp|", a["max"] <= pc["max"], a["max"], pc["max"], "<="))
        if "flips_max" in pc:
            out.append(check(part + ": flips", s["flips"] <= pc["flips_max"], s["flips"], pc["flips_max"], "<= (absolute)"))
            mm = s["max_flip_reference_margin"]
            out.append(check(part + ": flips only at reference margin < %.2f" % pc["flip_margin_below"],
                             mm is None or mm < pc["flip_margin_below"], mm, pc["flip_margin_below"], "<"))
        if "flip_rate" in pc:
            out.append(check(part + ": flip rate", s["flip_rate"] <= pc["flip_rate"], s["flip_rate"], pc["flip_rate"], "<="))
        if preset == "T1" and part == "d3u":
            if d3_state_once is None:
                out.append(skipped("d3u: within 2x Torch per-row vs state-once distance + 0.001",
                                   "needs --d3-state-once-mean-dp (Torch per-row vs state-once mean |dp|)"))
            else:
                lim = 2 * d3_state_once + 0.001
                out.append(check("d3u: within 2x Torch per-row vs state-once distance + 0.001",
                                 a["mean"] <= lim, a["mean"], lim, "<="))
    if "mixed" in cfg:
        m = scopes.get("mixed")
        if m is None or not m["units"]:
            out.append(skipped("mixed", "no mixed units"))
        else:
            mc = cfg["mixed"]
            out.append(check("mixed: argmax agreement", m["argmax_agreement"] >= mc["agreement"],
                             m["argmax_agreement"], mc["agreement"], ">="))
            if "mean" in mc:
                out.append(check("mixed: mean |dp|", m["abs_dp"]["mean"] <= mc["mean"], m["abs_dp"]["mean"], mc["mean"], "<="))
    if preset == "T3":
        if native_vs_published is None or reference_vs_published is None:
            out.append(skipped("agreement with published not worse than reference's by > 0.3 points",
                               "needs --published (native/candidate vs published and --reference vs published)"))
        else:
            lim = reference_vs_published - cfg["published_agreement_margin"]
            out.append(check("agreement with published vs reference's", native_vs_published >= lim,
                             native_vs_published, lim, ">= reference - 0.003"))
    for part, t in result["token_counts"].items():
        out.append(check(part + ": token counts equal", t["equal"] == t["rows"], t["equal_fraction"], 1.0, "=="))
    if result["rows_compared"] == 0:
        out.append(check("rows compared", False, 0, ">0", ">"))
    if result["structural_problem_count"]:
        out.append(check("structural problems", False, result["structural_problem_count"], 0, "=="))
    return out


def markdown(result, checks, preset):
    L = ["# REAX comparison%s" % (" (preset %s)" % preset if preset else ""), "",
         "Rows compared %d; native only %d; reference only %d." % (
             result["rows_compared"], result["rows_native_only"], result["rows_reference_only"]), ""]
    L += ["| scope | units | mean dp | p99 dp | max dp | mean KL | agreement (Wilson 95) | flips | flips by margin <0.05/<0.10/<0.20/>=0.20 | score delta mean/max |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    f = lambda x: "-" if x is None else ("%.5g" % x)
    for name, s in result["scopes"].items():
        w = s["argmax_agreement_wilson95"]
        fb = s["flips_by_reference_margin"]
        L.append("| %s | %d | %s | %s | %s | %s | %s (%s..%s) | %d | %s | %s/%s |" % (
            name, s["units"], f(s["abs_dp"]["mean"]), f(s["abs_dp"]["p99"]), f(s["abs_dp"]["max"]),
            f(s["mean_kl_ref_to_native"]), f(s["argmax_agreement"]), f(w[0]), f(w[1]), s["flips"],
            "/".join(str(fb[b]) for b, _ in BUCKETS), f(s["score_expectation_delta"]["mean"]),
            f(s["score_expectation_delta"]["max"])))
    if result["token_counts"]:
        L += ["", "Token counts: " + ", ".join("%s %d/%d equal" % (p, t["equal"], t["rows"]) for p, t in result["token_counts"].items())]
    L += ["", "## Per benchmark (mixed)", "", "| benchmark | units | flips | agreement | mean dp |", "|---|---|---|---|---|"]
    for g, v in result["scopes"].get("mixed", {}).get("per_benchmark", {}).items():
        L.append("| %s | %d | %d | %s | %s |" % (g, v["units"], v["flips"], f(v["agreement"]), f(v["mean_abs_dp"])))
    if checks:
        L += ["", "## Checks", "", "| check | status | value | limit |", "|---|---|---|---|"]
        for c in checks:
            L.append("| %s | %s | %s | %s %s |" % (c["check"], c["status"], f(c["value"]) if isinstance(c["value"], (int, float)) else c["value"], c["rule"], c["limit"]))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--native", required=True)
    ap.add_argument("--reference", required=True)
    ap.add_argument("--preset", choices=sorted(PRESETS))
    ap.add_argument("--published", help="published JSONL (T3: agreement of candidate and reference with it)")
    ap.add_argument("--d3-state-once-mean-dp", type=float, help="T1 D3 extra bound input")
    ap.add_argument("--json-out")
    ap.add_argument("--md-out")
    ap.add_argument("--strict", action="store_true", help="treat not_evaluated checks as failures")
    a = ap.parse_args(argv)
    try:
        nat, ns = load_run(a.native)
        ref, rs = load_run(a.reference)
        result = compare(nat, ref)
        result["skipped_rows"] = {"native": ns, "reference": rs}
        checks = []
        if a.preset:
            nvp = rvp = None
            if a.published:
                pub, _ = load_run(a.published)
                nvp, _ = agreement_with(nat, pub)
                rvp, _ = agreement_with(ref, pub)
                result["agreement_with_published"] = {"native": nvp, "reference": rvp}
            checks = evaluate_preset(a.preset, result, nvp, rvp, a.d3_state_once_mean_dp)
            result["preset"] = {"name": a.preset, "doc": PRESETS[a.preset]["doc"], "checks": checks}
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
        print("compare.py: %s" % e, file=sys.stderr)
        return 2
    md = markdown(result, checks, a.preset)
    if a.json_out:
        with open(a.json_out, "w") as f:
            json.dump(result, f, indent=1, sort_keys=True)
            f.write("\n")
    if a.md_out:
        with open(a.md_out, "w") as f:
            f.write(md)
    if not (a.json_out or a.md_out):
        print(md)
    bad = [c for c in checks if c["status"] == "fail" or (a.strict and c["status"] == "not_evaluated")]
    if bad:
        print("FAILED: " + "; ".join(c["check"] for c in bad), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
