#!/usr/bin/env python3
"""Q45 analysis: native S-main prefix runs (ship-candidate profiles) vs the published release run.

usage: g2b-analyze.py WORK OUT.json
WORK holds (copied from compute data/, refs/, out/):
  smain.official.jsonl smain.requests.jsonl
  native-smain-<member>-<tag>/{results.jsonl,exclusions.json}  and  status/<member>/{status.json,mem.tsv}
Member/tag: d3u-d3u-q8, utopia-utopia-q8, karpo-karpo-reference.
Runs compare.py T2 per member and for the offline mix (mix.py official equal-weight mix with the published
coverage rule), then explains every mixed flip by member.
"""
import glob, json, os, subprocess, sys, statistics
HERE = os.path.dirname(os.path.abspath(__file__))
TD = os.path.abspath(os.path.join(HERE, "../../../../../tests/reax-decision"))
sys.path.insert(0, TD)
import mix  # noqa: E402

W, OUT = sys.argv[1], sys.argv[2]
RUNS = {"d3u": "d3u-q8", "utopia": "utopia-q8", "karpo": "karpo-packed"}
PARTS = ("utopia", "karpo", "d3u")
GiB = 1 << 30
CHUNKS = json.load(open(f"{W}/chunks.json")) if os.path.exists(f"{W}/chunks.json") else {}  # member -> row indices where a job chunk (re)started


def jl(p):
    return [json.loads(l) for l in open(p) if l.strip()]


off = {r["id"]: r for r in jl(f"{W}/smain.official.jsonl")}
reqs = {r["id"]: r for r in jl(f"{W}/smain.requests.jsonl")}
os.makedirs(f"{W}/cmp", exist_ok=True)


def write_cmp(path, rows):
    with open(path, "w") as f:
        for i, r in rows.items():
            f.write(json.dumps({"id": i, "response": {"answers": r["answers"], "provenance": {
                "part_probabilities": r["part_probabilities"],
                "parts": {p: {"tokens": t} for p, t in (r.get("tokens") or {}).items()}}}}) + "\n")


with open(f"{W}/cmp/published.jsonl", "w") as f:
    for i, r in off.items():
        f.write(json.dumps({"id": i, "response": {"answers": r["response"]["answers"], "provenance": {
            "part_probabilities": r["part_probabilities"],
            "parts": {p: {"tokens": v.get("tokens")} for p, v in (r.get("parts") or {}).items() if v.get("status") == "used"}}}}) + "\n")


def run_cmp(tag, native, preset="T2"):
    jo = f"{W}/cmp/{tag}.json"
    p = subprocess.run([sys.executable, f"{TD}/compare.py", "--native", native, "--reference", f"{W}/cmp/published.jsonl",
                        "--preset", preset, "--json-out", jo, "--md-out", f"{W}/cmp/{tag}.md"], capture_output=True, text=True)
    return {"exit": p.returncode, "result": json.load(open(jo)) if os.path.exists(jo) else {"error": p.stderr[-500:]}}


def sampler(path):
    gtt, avail = [], []
    for l in open(path):
        t = l.split()
        if len(t) >= 4:
            gtt.append(int(t[1])); avail.append(int(t[3]))
    return {"peak_gtt_gib": max(gtt) / GiB, "min_mem_available_gib": min(avail) / 1048576}


res = {"members": {}, "mixed": None, "flips": []}
native = {}
for m, tag in RUNS.items():
    d = f"{W}/native-smain-{m}-{tag}"
    if not os.path.exists(f"{d}/results.jsonl"):
        continue
    ex = json.load(open(f"{d}/exclusions.json"))
    rows, errors, walls, toks = {}, [], {}, {}
    for r in jl(f"{d}/results.jsonl"):
        resp = r["response"]
        walls[r["id"]] = r["wall_s"]
        if not resp or "error" in resp or "answers" not in resp:
            errors.append({"id": r["id"], "error": (resp or {}).get("error") or r.get("raw")}); continue
        pr = resp["provenance"]
        rows[r["id"]] = {"answers": resp["answers"], "part_probabilities": pr["part_probabilities"],
                         "tokens": {m: pr["parts"][m]["tokens"]}, "engine_loads": (pr.get("resident") or {}).get("engine_loads")}
        toks[r["id"]] = pr["parts"][m]["tokens"]
    native[m] = rows
    write_cmp(f"{W}/cmp/native-{m}.jsonl", rows)
    ids = list(walls)
    starts = set([0] + CHUNKS.get(m, []))  # first row of every job chunk includes the weight load
    warm_ids = [i for k, i in enumerate(ids) if k not in starts]
    warm = [walls[i] for i in warm_ids]
    wt = sum(toks.get(i, 0) for i in warm_ids)
    nq = {i: len(off[i]["response"]["answers"]) for i in ids}
    split = {}
    for name, sel in (("single_question", lambda q: q == 1), ("multi_question", lambda q: q > 1)):
        w_ = [walls[i] for i in warm_ids if sel(nq[i])]
        t_ = sum(toks.get(i, 0) for i in warm_ids if sel(nq[i]))
        split[name] = {"rows": len(w_), "wall_s": sum(w_), "mean_s_per_request": statistics.mean(w_) if w_ else None,
                       "official_tokens": t_, "official_tokens_per_s": t_ / sum(w_) if w_ else None}
    mr = {"profile_tag": tag, "split_by_question_count": split, "context": ex["context"], "rows_requested": ex["kept"] + len(ex["excluded"]),
          "rows_run": len(walls), "answered": len(rows), "errors": errors, "exclusions": ex["excluded"],
          "engine_loads": sorted({r["engine_loads"] for r in rows.values()}),
          "wall_total_s": sum(walls.values()), "first_request_s": walls[ids[0]],
          "steady_s_per_request_mean": statistics.mean(warm), "steady_s_per_request_median": statistics.median(warm),
          "steady_wall_s": sum(warm), "steady_rows": len(warm), "tokens_total_official": sum(toks.values()),
          "steady_official_tokens_per_s": wt / sum(warm) if warm else None,
          "slowest": sorted(((w, toks.get(i), i[:60]) for i, w in walls.items()), reverse=True)[:5]}
    sds = sorted(glob.glob(f"{W}/status/{m}/*/"))
    mr["chunks"] = [{"dir": os.path.basename(x.rstrip("/")), **json.load(open(x + "status.json"))} for x in sds]
    samp = [sampler(x + "mem.tsv") for x in sds]
    if samp:
        mr["peak_gtt_gib"] = max(x["peak_gtt_gib"] for x in samp)
        mr["min_mem_available_gib"] = min(x["min_mem_available_gib"] for x in samp)
    mr["chunk_start_rows"] = sorted(starts)
    mr["load_row_walls_s"] = [walls[ids[k]] for k in sorted(starts) if k < len(ids)]
    mm = []
    for i, t in toks.items():
        o = off[i]["parts"][m]["tokens"]
        if o != t: mm.append({"id": i, "native": t, "official": o})
    mr["tokens_vs_official"] = {"checked": len(toks), "mismatches": mm}
    mr["T2"] = run_cmp(f"{m}-T2", f"{W}/cmp/native-{m}.jsonl")
    res["members"][m] = mr

# ---- offline mix (official equal weights, published coverage rule: parts the published run used for the row,
# further restricted to parts that native actually answered)
if all(m in native for m in PARTS):
    mixed, flips, nrows = {}, [], 0
    for i, o in off.items():
        if i not in reqs: continue
        if i not in native['karpo']: continue  # Q45: restrict to the completed Karpo prefix
        have = [m for m in PARTS if i in native[m]]
        if not have: continue
        wc = o.get("weights_config") or {p: 1 / 3 for p in PARTS}
        used = {p: wc[p] for p in have}
        parts = {p: native[p][i]["part_probabilities"][p] for p in used}
        q = reqs[i]["request"]["questions"]
        ans = mix.mix_python(q, parts, used)
        mixed[i] = {"answers": ans, "part_probabilities": parts, "tokens": {}}
        nrows += 1
    write_cmp(f"{W}/cmp/native-mixed.jsonl", mixed)
    res["mixed"] = run_cmp("mixed-T2", f"{W}/cmp/native-mixed.jsonl")
    res["mixed"]["rows"] = nrows

    def vec(a):
        if a.get("type") == "noul":
            return {"false": 1 - a["noul"], "true": a["noul"]}
        return dict(a["probabilities"])

    def am(d):
        return max(sorted(d), key=lambda k: d[k])

    def margin(d):
        s = sorted(d.values(), reverse=True); return s[0] - s[1]

    for i, r in mixed.items():
        for qid, na in r["answers"].items():
            pd, nd = vec(off[i]["response"]["answers"][qid]), vec(na)
            if am(pd) == am(nd): continue
            w, n_ = am(pd), am(nd)
            contrib = {}
            per = {}
            for p in r["part_probabilities"]:
                pp = off[i]["part_probabilities"][p][qid]
                npp = r["part_probabilities"][p][qid]
                # shift of this member's probability toward the native winner, relative to the published winner
                contrib[p] = (npp[n_] - npp[w]) - (pp[n_] - pp[w])
                per[p] = {"published_argmax": am(pp), "native_argmax": am(npp), "own_flip": am(pp) != am(npp),
                          "published_margin": margin(pp), "mean_abs_dp": sum(abs(pp[k] - npp[k]) for k in pp) / len(pp),
                          "shift_toward_native_winner": contrib[p]}
            driver = max(contrib, key=lambda p: contrib[p])
            res["flips"].append({"id": i, "question": qid, "benchmark": i.split(":")[1] if ":" in i else i,
                                 "published_winner": w, "native_winner": n_, "published_mixed_margin": margin(pd),
                                 "native_mixed_margin": margin(nd), "driver": driver,
                                 "shifts_sum": sum(contrib.values()), "members": per})
json.dump(res, open(OUT, "w"), indent=1)
print("wrote", OUT)

# ---- attribution of per-row time (Gemma members): by questions per row and by official tokens
def attribution(m):
    d = f"{W}/native-smain-{m}-{RUNS[m]}"
    rows = jl(f"{d}/results.jsonl")
    ex = set(CHUNKS.get(m, []))
    data = []
    for k, r in enumerate(rows):
        if k == 0 or k in ex: continue  # rows that include the weight load
        o = off[r["id"]]
        data.append((r["id"], len(o["response"]["answers"]), o["parts"][m]["tokens"], r["wall_s"]))
    tot = sum(x[3] for x in data)
    buckets = [("1", 1, 1), ("2-8", 2, 8), ("9-19", 9, 19), ("32-43", 20, 99)]
    bt = {}
    for name, lo, hi in buckets:
        s = [x for x in data if lo <= x[1] <= hi]
        bt[name] = {"rows": len(s), "wall_s": sum(x[3] for x in s), "share_of_wall": sum(x[3] for x in s) / tot,
                    "tokens": sum(x[2] for x in s), "s_per_question": sum(x[3] for x in s) / max(1, sum(x[1] for x in s)),
                    "ms_per_token": 1000 * sum(x[3] for x in s) / max(1, sum(x[2] for x in s))}
    by_bench = {}
    for i, q, t, w in data:
        b = by_bench.setdefault(i.split(":")[1], {"rows": 0, "wall_s": 0.0, "questions": 0, "tokens": 0})
        b["rows"] += 1; b["wall_s"] += w; b["questions"] += q; b["tokens"] += t
    top = sorted(by_bench.items(), key=lambda kv: -kv[1]["wall_s"])[:8]
    # OLS wall = a*tokens + b*questions + c  (numpy-free normal equations)
    import numpy as np
    X = np.array([[x[2], x[1], 1.0] for x in data]); y = np.array([x[3] for x in data])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    pred = X @ coef
    r2 = 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    X2 = np.array([[x[2], 1.0] for x in data]); c2, *_ = np.linalg.lstsq(X2, y, rcond=None)
    p2 = X2 @ c2; r2t = 1 - ((y - p2) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    X3 = np.array([[x[1], 1.0] for x in data]); c3, *_ = np.linalg.lstsq(X3, y, rcond=None)
    p3 = X3 @ c3; r2q = 1 - ((y - p3) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    # quadratic-in-tokens-times-questions probe: wall vs tokens*questions
    X4 = np.array([[x[2] * x[1], 1.0] for x in data]); c4, *_ = np.linalg.lstsq(X4, y, rcond=None)
    p4 = X4 @ c4; r2tq = 1 - ((y - p4) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    topr = sorted(data, key=lambda x: -x[3])[:10]
    return {"rows": len(data), "wall_s": tot, "by_question_count": bt,
            "top_benchmarks_by_wall": [{"benchmark": k, **v, "share_of_wall": v["wall_s"] / tot} for k, v in top],
            "ols_wall_vs_tokens_questions": {"s_per_token": coef[0], "s_per_question": coef[1], "intercept_s": coef[2], "r2": r2},
            "r2_tokens_only": r2t, "r2_questions_only": r2q, "r2_tokens_x_questions": r2tq, "slope_s_per_token_x_question": c4[0],
            "top_rows": [{"id": x[0][:70], "questions": x[1], "tokens": x[2], "wall_s": x[3]} for x in topr],
            "top10_share_of_wall": sum(x[3] for x in topr) / tot}

for m in ("utopia",):
    if m in res["members"]:
        res["members"][m]["attribution"] = attribution(m)
json.dump(res, open(OUT, "w"), indent=1)
