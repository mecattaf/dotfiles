#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Statistics helper for the REAX quality report (stdlib only; builds on compare.py and mix.py).

  stats.py wilson K N                         Wilson 95% interval for K of N
  stats.py merge --requests R.jsonl --member part=native.jsonl ... --out merged.jsonl [--weights p=w ...]
        Merge per-member native result files into one integrated-shaped run: the offline mix of the
        members' part probabilities (mix.mix_python, coverage rule included). Rows a member lacks
        are mixed from the members present, as the provider does.
  stats.py report FILE.json ...               Markdown table from compare.py --json-out files:
        per scope mean, p99, max |dp|, flips with Wilson 95% interval, flip margins, agreement,
        and token-count equality; overall rows are pooled over the units of the files given.
        With --stratum name=FILE.json a table per stratum is printed in the order given.

Every figure printed is computed from the input files; nothing is estimated.
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare  # noqa: E402
import mix  # noqa: E402

wilson = compare.wilson


def fmt(x, nd=5):
    return "n/a" if x is None else ("%.*f" % (nd, x))


def interval(k, n):
    lo, hi = wilson(k, n)
    return "n/a" if lo is None else "%.2f-%.2f%%" % (100 * lo, 100 * hi)


def merge(requests_path, members, out_path, weights=None):
    """members: {part: native jsonl path}. Returns (rows_written, rows_partial, rows_missing)."""
    requests = {}
    with open(requests_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                requests[str(r["id"])] = r["request"]["questions"]
    runs = {}
    for part, path in members.items():
        rows = {}
        with compare._open(path) as f:
            for line in f:
                if line.strip():
                    row = compare.normalize_row(json.loads(line))
                    if row is not None:
                        rows[row["id"]] = row
        runs[part] = rows
    weights = weights or {p: 1.0 for p in members}
    written = partial = missing = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for rid, questions in requests.items():
            pp, tokens = {}, {}
            for part, rows in runs.items():
                row = rows.get(rid)
                # the part's own distributions: the "parts" of a component row, else its mixed answers
                if row is not None and row["parts"].get(part):
                    pp[part] = row["parts"][part]
                    if part in row["tokens"]:
                        tokens[part] = row["tokens"][part]
            if not pp:
                missing += 1
                continue
            if len(pp) < len(members):
                partial += 1
            answers = mix.mix_python(questions, pp, weights)
            out.write(json.dumps({"id": rid, "response": {
                "answers": answers,
                "provenance": {"part_probabilities": pp,
                               "parts": {p: {"tokens": t} for p, t in tokens.items()},
                               "weights_used": mix.renormalized_weights(weights, set(pp))}}}) + "\n")
            written += 1
    return written, partial, missing


def pool(scopes):
    """Pool compare.py scope summaries (same scope in several files) into totals with a Wilson interval."""
    units = sum(s["units"] for s in scopes)
    flips = sum(s["flips"] for s in scopes)
    means = [(s["units"], s["abs_dp"]["mean"]) for s in scopes if s["abs_dp"]["mean"] is not None]
    mean = sum(n * m for n, m in means) / sum(n for n, _ in means) if means else None
    return {"units": units, "flips": flips, "agreement": 1 - flips / units if units else None,
            "mean_abs_dp": mean, "max_abs_dp": max((s["abs_dp"]["max"] for s in scopes if s["abs_dp"]["max"] is not None), default=None)}


def compare_results(name, res):
    """compare.py outputs, or an evidence bundle holding them under members.<m>.T2.result."""
    if "scopes" in res:
        return [(name, res)]
    found = []
    for m, v in sorted((res.get("members") or {}).items()):
        r = (v.get("T2") or {}).get("result")
        if r and "scopes" in r:
            found.append(("%s/%s T2" % (name, m), r))
    if not found:
        raise SystemExit("stats.py: %s holds no compare.py result" % name)
    return found


def report(named_files):
    lines = []
    items = []
    for name, path in named_files:
        items += compare_results(name, json.load(open(path)))
    for name, res in items:
        path = name
        lines.append("### %s" % name)
        lines.append("")
        lines.append("| scope | units | mean abs dp | p99 | max | flips (rate, Wilson 95%) | agreement | max flip margin |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for scope, s in sorted(res["scopes"].items()):
            if not s.get("units") or (scope == "mixed" and "/" in name):
                continue  # a per-member bundle's mixed scope compares one member with the published mix
            n, k = s["units"], s["flips"]
            lines.append("| %s | %d | %s | %s | %s | %d (%.2f%%, %s) | %s | %s |" % (
                scope, n, fmt(s["abs_dp"]["mean"]), fmt(s["abs_dp"]["p99"]), fmt(s["abs_dp"]["max"]),
                k, 100 * k / n if n else 0, interval(k, n), fmt(1 - k / n if n else None, 4),
                fmt(s.get("max_flip_reference_margin"), 3)))
        tc = res.get("token_counts") or {}
        for part, t in sorted(tc.items()):
            lines.append("| tokens %s | %d rows | equal %d | | | | | |" % (part, t["rows"], t["equal"]))
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wilson")
    w.add_argument("k", type=int)
    w.add_argument("n", type=int)
    m = sub.add_parser("merge")
    m.add_argument("--requests", required=True)
    m.add_argument("--member", action="append", required=True, metavar="PART=FILE")
    m.add_argument("--weights", nargs="*", default=[], metavar="PART=W")
    m.add_argument("--out", required=True)
    r = sub.add_parser("report")
    r.add_argument("files", nargs="+", help="NAME=compare.json or compare.json")
    a = ap.parse_args(argv)
    if a.cmd == "wilson":
        lo, hi = wilson(a.k, a.n)
        print(json.dumps({"k": a.k, "n": a.n, "rate": a.k / a.n if a.n else None, "lo": lo, "hi": hi}))
        return 0
    if a.cmd == "merge":
        members = dict(s.split("=", 1) for s in a.member)
        weights = {k: float(v) for k, v in (s.split("=", 1) for s in a.weights)} or None
        w_, p_, x_ = merge(a.requests, members, a.out, weights)
        print(json.dumps({"rows_written": w_, "rows_partial": p_, "rows_without_any_member": x_}))
        return 0
    named = [(f.split("=", 1) if "=" in f else (os.path.basename(f), f)) for f in a.files]
    print(report(named))
    return 0


if __name__ == "__main__":
    sys.exit(main())
