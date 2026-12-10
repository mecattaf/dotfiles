#!/usr/bin/env python3
"""Q46 analysis: integrated resident REAX ensemble (shipping configuration) vs the published release run.

usage: q46-analyze.py WORK OUT.json [--final] [--rows N]
WORK holds (copied from compute):
  smain.official.jsonl smain344.requests.jsonl (id, request; only the id order is used)
  results.jsonl                       wp/R4/runs/q46-smain/results.jsonl
  jobs/<step>-<stamp>/{job.log,status.json,mem.tsv}   the kit's out/q46-smain-NN-* dirs
Rows are the first N completed rows in manifest order (default: the longest completed prefix).
Reuses tests/reax-decision/compare.py (T2 preset, scopes mixed + each member). Options are aligned by key.
No benchmark text is written to OUT: only ids, metrics and flip attribution.
"""
import glob, json, os, re, subprocess, sys, statistics
HERE = os.path.dirname(os.path.abspath(__file__))
TD = os.path.abspath(os.path.join(HERE, "../../../../../tests/reax-decision"))
sys.path.insert(0, TD)
import stats  # noqa: E402,F401  (Wilson helpers live in compare.wilson as well)
from compare import wilson  # noqa: E402

W, OUT = sys.argv[1], sys.argv[2]
FINAL = "--final" in sys.argv
ROWS = int(sys.argv[sys.argv.index("--rows") + 1]) if "--rows" in sys.argv else None
PARTS = ("utopia", "karpo", "d3u")
GiB = 1 << 30


def jl(p):
    return [json.loads(l) for l in open(p) if l.strip()]


off = {r["id"]: r for r in jl(f"{W}/smain.official.jsonl")}
order = [json.loads(l)["id"] for l in open(f"{W}/smain344.requests.jsonl") if l.strip()]
assert len(order) == 344 and all(i in off for i in order)
raw = {}
for r in jl(f"{W}/results.jsonl"):
    raw[r["id"]] = r  # last write wins (resumable driver)
# longest completed prefix of the manifest order (a row is complete when it has a response with answers)
def ok(r):
    resp = r.get("response")
    return bool(resp) and "error" not in resp and "answers" in resp
prefix = []
for i in order:
    if i in raw and ok(raw[i]):
        prefix.append(i)
    else:
        break
if ROWS:
    prefix = prefix[:ROWS]
N = len(prefix)
errors = [{"id": i, "error": ((raw[i].get("response") or {}).get("error") or raw[i].get("raw"))} for i in order if i in raw and not ok(raw[i])]
beyond = [i for i in raw if i not in set(prefix) and ok(raw[i])]
os.makedirs(f"{W}/cmp", exist_ok=True)

with open(f"{W}/cmp/published.jsonl", "w") as f:
    for i in prefix:
        r = off[i]
        f.write(json.dumps({"id": i, "response": {"answers": r["response"]["answers"], "provenance": {
            "part_probabilities": r["part_probabilities"],
            "parts": {p: {"tokens": v.get("tokens")} for p, v in (r.get("parts") or {}).items() if v.get("status") == "used"}}}}) + "\n")
with open(f"{W}/cmp/native.jsonl", "w") as f:
    for i in prefix:
        resp = raw[i]["response"]
        f.write(json.dumps({"id": i, "response": {"answers": resp["answers"], "provenance": {
            "part_probabilities": resp["provenance"]["part_probabilities"],
            "parts": {p: {"tokens": v.get("tokens")} for p, v in resp["provenance"]["parts"].items() if v.get("status") == "used"}}}}) + "\n")

jo = f"{W}/cmp/T2.json"
p = subprocess.run([sys.executable, f"{TD}/compare.py", "--native", f"{W}/cmp/native.jsonl", "--reference", f"{W}/cmp/published.jsonl",
                    "--preset", "T2", "--json-out", jo, "--md-out", f"{W}/cmp/T2.md"], capture_output=True, text=True)
cmp_ = json.load(open(jo))
BARS = {"utopia": 0.005, "d3u": 0.005, "karpo": 0.010}


def vec(a):
    if a.get("type") == "noul":
        return {"false": 1 - a["noul"], "true": a["noul"]}
    return dict(a["probabilities"])


def am(d):  # lexical tie-break as the official engine
    return max(sorted(d), key=lambda k: d[k])


def margin(d):
    s = sorted(d.values(), reverse=True)
    return s[0] - s[1]


# ---- per member, own computation (cross-checks compare.py): |dp| pooled over options, KL(pub||nat), flips
per_member = {}
for m in PARTS:
    adp, kl, flips, units = [], [], [], 0
    tok_eq, tok_chk, tok_mis = 0, 0, []
    for i in prefix:
        pp = off[i]["part_probabilities"].get(m) or {}
        npp = raw[i]["response"]["provenance"]["part_probabilities"].get(m) or {}
        for q, ref in pp.items():
            if q not in npp:
                continue
            units += 1
            nat = npp[q]
            keys = sorted(ref)
            adp += [abs(ref[k] - nat[k]) for k in keys]
            kl.append(sum(ref[k] * (__import__("math").log(max(ref[k], 1e-12)) - __import__("math").log(max(nat[k], 1e-12))) for k in keys if ref[k] > 0))
            if am(ref) != am(nat):
                flips.append({"id": i, "question": q, "published_margin": margin(ref), "native_margin": margin(nat)})
        ot = (off[i].get("parts") or {}).get(m, {}).get("tokens")
        nt = raw[i]["response"]["provenance"]["parts"].get(m, {}).get("tokens")
        tok_chk += 1
        if ot == nt:
            tok_eq += 1
        else:
            tok_mis.append({"id": i, "native": nt, "official": ot})
    adp.sort()
    lo, hi = wilson(len(flips), units)
    s = cmp_["scopes"].get(m, {})
    mean = sum(adp) / len(adp)
    per_member[m] = {
        "units": units, "mean_abs_dp": mean, "bar_mean": BARS[m], "mean_ok": mean <= BARS[m],
        "p99": adp[int(0.99 * (len(adp) - 1))], "max": adp[-1], "mean_kl": sum(kl) / len(kl),
        "flips": len(flips), "flip_rate": len(flips) / units, "flip_wilson95": [lo, hi], "flip_bar": 0.015,
        "flip_ok": len(flips) / units <= 0.015, "max_flip_published_margin": max((f["published_margin"] for f in flips), default=None),
        "tokens_equal": f"{tok_eq}/{tok_chk}", "token_mismatches": tok_mis,
        "compare_py_scope": {k: s.get(k) for k in ("units", "abs_dp", "mean_kl_ref_to_native", "flips", "flip_rate", "flip_rate_wilson95")} if s else None,
        "flip_list": flips,
        "verdict": "PASS" if (mean <= BARS[m] and len(flips) / units <= 0.015) else "FAIL"}

# ---- integrated (mixed) answers
mixed_flips, nq, adp_m = [], 0, []
for i in prefix:
    nat_ans = raw[i]["response"]["answers"]
    pub_ans = off[i]["response"]["answers"]
    nprov = raw[i]["response"]["provenance"]
    for q, pa in pub_ans.items():
        na = nat_ans.get(q)
        if na is None:
            continue
        nq += 1
        pd, nd = vec(pa), vec(na)
        adp_m += [abs(pd[k] - nd[k]) for k in pd if k in nd]
        w, n_ = am(pd), am(nd)
        if w == n_:
            continue
        contrib, per = {}, {}
        for p_ in PARTS:
            pp = off[i]["part_probabilities"].get(p_, {}).get(q)
            npp = nprov["part_probabilities"].get(p_, {}).get(q)
            if pp is None or npp is None:
                continue
            contrib[p_] = (npp[n_] - npp[w]) - (pp[n_] - pp[w])
            per[p_] = {"published_argmax": am(pp), "native_argmax": am(npp), "own_flip": am(pp) != am(npp),
                       "published_margin": margin(pp), "mean_abs_dp": sum(abs(pp[k] - npp[k]) for k in pp) / len(pp),
                       "shift_toward_native_winner": contrib[p_]}
        mixed_flips.append({"id": i, "question": q, "benchmark": i.split(":")[1] if ":" in i else i,
                            "published_winner": w, "native_winner": n_, "published_margin": margin(pd),
                            "native_margin": margin(nd), "driver": max(contrib, key=lambda k: contrib[k]) if contrib else None,
                            "shifts_sum": sum(contrib.values()), "members": per})
agree = nq - len(mixed_flips)
lo, hi = wilson(agree, nq)
ag = agree / nq
mmean = sum(adp_m) / len(adp_m)
max_flip_margin = max((f["published_margin"] for f in mixed_flips), default=0.0)
# T2 preset: >=99.0% passes; 98-99% only if every flip is low-margin (published margin < 0.10 bucket "<0.05/<0.10")
low_margin = all(f["published_margin"] < 0.10 for f in mixed_flips)
if ag >= 0.99:
    agree_verdict = "PASS"
elif ag >= 0.98 and low_margin:
    agree_verdict = "PASS (98-99% band, every flip low-margin)"
else:
    agree_verdict = "FAIL"
mixed_sc = cmp_["scopes"].get("mixed", {})
cov_nat, cov_pub, cov_diff = {}, {}, []
for i in prefix:
    c = raw[i]["response"]["provenance"].get("coverage")
    cp = off[i].get("coverage")
    cov_nat[c] = cov_nat.get(c, 0) + 1
    cov_pub[cp] = cov_pub.get(cp, 0) + 1
    if c != cp:
        cov_diff.append({"id": i, "native": c, "published": cp})
mixed = {"questions": nq, "agree": agree, "agreement": ag, "wilson95": [lo, hi], "bar_agreement": 0.99,
         "mean_abs_dp": mmean, "bar_mean": 0.004, "mean_ok": mmean <= 0.004, "flips": len(mixed_flips),
         "max_flip_published_margin": max_flip_margin, "all_flips_low_margin_lt_0.10": low_margin,
         "agreement_verdict": agree_verdict, "coverage_native": cov_nat, "coverage_published": cov_pub, "coverage_differs": cov_diff,
         "compare_py_scope": {k: mixed_sc.get(k) for k in ("units", "abs_dp", "mean_kl_ref_to_native", "flips", "argmax_agreement", "argmax_agreement_wilson95", "flips_by_reference_margin")} if mixed_sc else None}
flip_by_driver = {}
for f in mixed_flips:
    flip_by_driver[f["driver"]] = flip_by_driver.get(f["driver"], 0) + 1
mixed["flips_by_driver"] = flip_by_driver

# ---- throughput
steps = [d for d in sorted(glob.glob(f"{W}/jobs/q46-smain-*/")) if os.path.exists(d + "mem.tsv")]  # refused (rc 75) preflight dirs hold no run
starts = []  # (epoch of "pass1 start", dir)
for d in steps:
    log = open(d + "job.log").read() if os.path.exists(d + "job.log") else ""
    for m_ in re.finditer(r"pass1 start \S+ (\d+\.\d+)", log):
        starts.append((float(m_.group(1)), d))
starts.sort()
chunk_of, chunk_rows = {}, {}
for i in prefix:
    t0 = raw[i]["t0"]
    c = None
    for s, d in starts:
        if s <= t0 + 1:
            c = (s, d)
    chunk_of[i] = c
    chunk_rows.setdefault(c, []).append(i)
first_ids = {rows[0] for rows in chunk_rows.values()}
loads = [{"chunk": os.path.basename((c[1] or "").rstrip("/")) if c else None,
          "spawn_to_first_answer_s": (raw[rows[0]]["t1"] - c[0]) if c else None, "first_row_wall_s": raw[rows[0]]["wall_s"],
          "rows_in_chunk": len(rows), "load_ms_provenance": (raw[rows[0]]["response"]["provenance"].get("resident") or {}).get("load_ms")}
         for c, rows in chunk_rows.items()]
walls = {i: raw[i]["wall_s"] for i in prefix}
steady = [walls[i] for i in prefix if i not in first_ids]
ws = sorted(steady)
steady_ids = [i for i in prefix if i not in first_ids]
run_ms = {m: 0.0 for m in PARTS}
for i in steady_ids:
    for m in PARTS:
        run_ms[m] += (raw[i]["response"]["provenance"]["parts"].get(m) or {}).get("run_ms") or 0
tot_ms = sum(run_ms.values()) or 1
tok = {m: sum(off[i]["parts"][m]["tokens"] for i in steady_ids if m in (off[i].get("parts") or {})) for m in PARTS}
swall = sum(steady)
nqs = {i: len(off[i]["response"]["answers"]) for i in prefix}
multi = [walls[i] for i in steady_ids if nqs[i] > 1]
single = [walls[i] for i in steady_ids if nqs[i] == 1]


def sampler(path):
    gtt, avail = [], []
    for l in open(path):
        t = l.split()
        if len(t) >= 4 and t[1].isdigit():
            gtt.append(int(t[1])); avail.append(int(t[3]))  # cols: epoch gtt_used_bytes vram_used_bytes mem_available_kib
    return (max(gtt) / GiB, min(avail) / 1048576) if gtt else (None, None)


samp = [sampler(d + "mem.tsv") for d in steps if os.path.exists(d + "mem.tsv")]
statuses = [dict(json.load(open(d + "status.json")), dir=os.path.basename(d.rstrip("/"))) for d in steps if os.path.exists(d + "status.json")]
throughput = {
    "rows": N, "chunks": len(chunk_rows), "loads": loads, "steady_rows": len(steady),
    "wall_total_s": sum(walls.values()), "steady_wall_s": swall,
    "s_per_request_mean": statistics.mean(steady) if steady else None,
    "s_per_request_median": statistics.median(steady) if steady else None,
    "s_per_request_p90": ws[int(0.9 * (len(ws) - 1))] if ws else None, "s_per_request_max": ws[-1] if ws else None,
    "single_question": {"rows": len(single), "mean_s": statistics.mean(single) if single else None},
    "multi_question": {"rows": len(multi), "mean_s": statistics.mean(multi) if multi else None, "wall_s": sum(multi)},
    "official_tokens_per_s_utopia_basis": tok["utopia"] / swall if swall else None,
    "official_tokens_per_s_sum_members": sum(tok.values()) / swall if swall else None,
    "official_tokens_steady": tok,
    "run_ms_share": {m: run_ms[m] / tot_ms for m in PARTS}, "run_s_total": {m: run_ms[m] / 1000 for m in PARTS},
    "peak_gtt_gib": max((s[0] for s in samp), default=None), "min_mem_available_gib": min((s[1] for s in samp if s[1] is not None), default=None),
    "g2b_utopia_steady_s_per_row": 22.34, "g2b_utopia_steady_s_per_row_source": "g2b-smain-ship-candidate.json (Utopia alone, per-question path)",
    "job_statuses": statuses}
if steady:
    throughput["slowest"] = sorted(((walls[i], i[:60]) for i in steady_ids), reverse=True)[:5]

res = {"wp": "Q46", "rows": N, "final": FINAL, "rows_total": 344, "errors": errors, "rows_beyond_prefix": len(beyond),
       "per_member": {m: {k: v for k, v in per_member[m].items() if k != "flip_list"} for m in PARTS},
       "member_flips": {m: per_member[m]["flip_list"] for m in PARTS},
       "mixed": mixed, "flips": mixed_flips, "throughput": throughput,
       "compare_py_exit": p.returncode,
       "all_bars_met": all(per_member[m]["verdict"] == "PASS" for m in PARTS) and mixed["mean_ok"] and agree_verdict.startswith("PASS")}
json.dump(res, open(OUT, "w"), indent=1, default=str)
print(json.dumps({"rows": N, "all_bars_met": res["all_bars_met"], "agreement": ag, "wilson": [lo, hi], "mixed_flips": len(mixed_flips),
                  "mixed_mean_dp": mmean, **{m: (per_member[m]["mean_abs_dp"], per_member[m]["flip_rate"]) for m in PARTS}}, indent=1))
