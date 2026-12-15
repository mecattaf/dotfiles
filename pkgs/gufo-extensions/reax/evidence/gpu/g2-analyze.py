#!/usr/bin/env python3
"""G2 analysis: native component runs vs Torch references and published rows.

usage: g2-analyze.py WORK OUT.json
WORK holds (copied from compute refs/ and data/):
  pset.official.jsonl pset.requests.jsonl
  native-<m>/{results.jsonl,results-traced.jsonl,traces/}      m in d3u utopia karpo
  torch-d3-row/ torch-d3-state/ torch-karpo-w4a16/ [torch-utopia/]   (results.jsonl + traces/)
Converts every side to compare.py's row layout, runs compare.py T1/T2 per member,
the offline mixed T2 (mix.py python port), trace_compare per traced question.
"""
import json, os, subprocess, sys, glob
HERE = os.path.dirname(os.path.abspath(__file__))
TD = os.path.abspath(os.path.join(HERE, "../../../../../tests/reax-decision"))
sys.path.insert(0, TD)
import mix, trace_compare  # noqa: E402
import numpy as np  # noqa: E402

W = sys.argv[1]
OUT = sys.argv[2]
PARTS = ("utopia", "karpo", "d3u")


def jl(p):
    return [json.loads(l) for l in open(p) if l.strip()]


def answer_dist(a):
    if a.get("type") == "noul":
        return {"false": 1 - a["noul"], "true": a["noul"]}
    return dict(a["probabilities"])


def conv_native(m):
    rows = {}
    for r in jl(f"{W}/native-{m}/results.jsonl"):
        resp = r["response"]
        rows[r["id"]] = {"wall": r["wall_s"], "resp": resp}
    return rows


def conv_torch(path, part):
    rows = {}
    for r in jl(path):
        resp = r.get("response") or {"answers": r.get("answers")}
        ans = resp.get("answers") or {}
        if not ans:
            continue
        rows[r["id"]] = {"part_probabilities": {part: {q: answer_dist(a) for q, a in ans.items()}},
                         "tokens": r.get("tokens", r.get("tokens_per_row")), "answers": ans, "raw": r}
    return rows


def write_cmp(path, rows):
    with open(path, "w") as f:
        for i, r in rows.items():
            f.write(json.dumps({"id": i, "response": {"answers": r["answers"], "provenance": {
                "part_probabilities": r["part_probabilities"],
                "parts": {p: {"tokens": r["tokens"]} for p in r["part_probabilities"] if r.get("tokens") is not None}}}}) + "\n")


pub = {}
for r in jl(f"{W}/pset.official.jsonl"):
    if r.get("part_probabilities"):
        pub[r["id"]] = r
reqs = {r["id"]: r for r in jl(f"{W}/pset.requests.jsonl")}
os.makedirs(f"{W}/cmp", exist_ok=True)

# published in compare layout (full response, all parts)
with open(f"{W}/cmp/published.jsonl", "w") as f:
    for i, r in pub.items():
        f.write(json.dumps({"id": i, "response": {"answers": r["response"]["answers"], "provenance": {
            "part_probabilities": r["part_probabilities"],
            "parts": {p: {"tokens": v.get("tokens")} for p, v in (r.get("parts") or {}).items()}}}}) + "\n")

res = {"members": {}, "mixed": None}
native = {}
for m in PARTS:
    if not os.path.exists(f"{W}/native-{m}/results.jsonl"):
        continue
    n = conv_native(m)
    native[m] = n
    rows = {}
    errors = []
    for i, x in n.items():
        resp = x["resp"]
        if not resp or "error" in resp or "answers" not in resp:
            errors.append({"id": i, "error": (resp or {}).get("error")})
            continue
        pr = resp["provenance"]
        rows[i] = {"answers": resp["answers"], "part_probabilities": pr["part_probabilities"],
                   "tokens": pr["parts"][m]["tokens"]}
    write_cmp(f"{W}/cmp/native-{m}.jsonl", rows)
    walls = [x["wall"] for x in n.values()]
    toks = {i: x["resp"]["provenance"]["parts"][m]["tokens"] for i, x in n.items() if x["resp"] and "provenance" in x["resp"] and "parts" in x["resp"]["provenance"] and m in x["resp"]["provenance"]["parts"]}
    mr = {"rows": len(n), "answered": len(rows), "errors": errors,
          "wall_total_s": sum(walls), "wall_first_s": n[next(iter(n))]["wall"] if n else None,
          "tokens_total": sum(toks.values()), "compare": {}}
    # tokens vs official
    mism = []
    chk = 0
    for i, t in toks.items():
        off = (pub.get(i, {}).get("parts") or {}).get(m, {}).get("tokens")
        if off is not None:
            chk += 1
            if off != t:
                mism.append({"id": i, "native": t, "official": off})
    mr["tokens_vs_official"] = {"checked": chk, "mismatches": mism}
    # throughput excluding the first request (warm), tokens/s over all rows
    ws = sorted(((x["wall"], toks.get(i, 0)) for i, x in n.items()))
    mr["tokens_per_s_all"] = mr["tokens_total"] / sum(walls) if walls else None
    res["members"][m] = mr

    def run_cmp(tag, ref_path, preset, extra=()):
        jo, mo = f"{W}/cmp/{m}-{tag}.json", f"{W}/cmp/{m}-{tag}.md"
        p = subprocess.run([sys.executable, f"{TD}/compare.py", "--native", f"{W}/cmp/native-{m}.jsonl",
                            "--reference", ref_path, "--preset", preset, "--json-out", jo, "--md-out", mo, *extra],
                           capture_output=True, text=True)
        try:
            j = json.load(open(jo))
        except Exception:
            j = {"error": p.stderr[-500:]}
        mr["compare"][tag] = {"exit": p.returncode, "json": jo, "result": j}
    run_cmp("T2-vs-published", f"{W}/cmp/published.jsonl", "T2")
    # Torch T1
    refs = {"d3u": [("d3-row", "torch-d3-row"), ("d3-state-once", "torch-d3-state")],
            "karpo": [("karpo-w4a16", "torch-karpo-w4a16")],
            "utopia": [("utopia-bf16", "torch-utopia")]}[m]
    for tag, d in refs:
        p = f"{W}/{d}/results.jsonl"
        if not os.path.exists(p):
            mr["compare"]["T1-vs-" + tag] = {"status": "reference absent"}
            continue
        t = conv_torch(p, m)
        write_cmp(f"{W}/cmp/{d}.jsonl", t)
        extra = ["--d3-state-once-mean-dp", "0.000244"] if (m == "d3u" and tag == "d3-row") else []
        run_cmp("T1-vs-" + tag, f"{W}/cmp/{d}.jsonl", "T1", extra)

# offline mixed (three native parts) vs published, T2 mixed
if all(m in native for m in PARTS):
    mixed = {}
    for i, r in pub.items():
        parts = {}
        for m in PARTS:
            resp = native[m].get(i, {}).get("resp")
            if resp and "provenance" in resp and "part_probabilities" in resp["provenance"]:
                parts[m] = resp["provenance"]["part_probabilities"][m]
        if not parts:
            continue
        # weights_used from published (coverage rule)
        wc = r.get("weights_config") or {p: 1 / 3 for p in PARTS}
        used = {p: wc[p] for p in parts}
        q = reqs[i]["request"]["questions"]
        ans = mix.mix_python(q, {p: parts[p] for p in used}, used)
        mixed[i] = {"answers": ans, "part_probabilities": {p: parts[p] for p in used}, "tokens": None}
    write_cmp(f"{W}/cmp/native-mixed.jsonl", mixed)
    jo = f"{W}/cmp/mixed-T2.json"
    p = subprocess.run([sys.executable, f"{TD}/compare.py", "--native", f"{W}/cmp/native-mixed.jsonl",
                        "--reference", f"{W}/cmp/published.jsonl", "--preset", "T2", "--json-out", jo,
                        "--md-out", f"{W}/cmp/mixed-T2.md"], capture_output=True, text=True)
    res["mixed"] = {"exit": p.returncode, "result": json.load(open(jo)) if os.path.exists(jo) else p.stderr[-500:]}


# ------------------------------------------------------------------ traces
def native_trace_units(tdir, part):
    idx = json.load(open(f"{tdir}/{part}/index.json"))
    out = []
    for u in idx["units"]:
        def ld(k):
            if k not in u or u[k] is None:
                return None
            return np.fromfile(f"{tdir}/{part}/{u[k]['file']}", "<f4").reshape(u[k]["shape"])
        out.append((u, ld("layers"), ld("final_hidden"), ld("logits")))
    return idx, out


def torch_trace(refdir, row, qi):
    f = row["trace"]["files"]
    k = list(f)[qi]
    base = f"{W}/{refdir}/traces/"
    g = lambda s: np.load(base + f[k][s]).astype(np.float64) if s in f[k] else None
    return k, g("layers"), g("final"), g("logits255")


res["traces"] = {}
for m, refdir in (("d3u", "torch-d3-row"), ("karpo", "torch-karpo-w4a16"), ("utopia", "torch-utopia")):
    tp = f"{W}/native-{m}/results-traced.jsonl"
    rp = f"{W}/{refdir}/results.jsonl"
    if not (os.path.exists(tp) and os.path.exists(rp)):
        continue
    trows = {r["id"]: r for r in jl(rp)}
    tr = {"traced": 0, "untraced": [], "items": []}
    for r in jl(tp):
        d = (r["response"] or {}).get("provenance", {}).get("trace")
        if not d:
            tr["untraced"].append(r["id"])
            continue
        d = d.replace("/tmp/reax-gpu-qualification/refs", W)
        tr["traced"] += 1
        row = trows.get(r["id"])
        if not row or not row.get("trace"):
            tr["items"].append({"id": r["id"], "note": "no torch trace"})
            continue
        try:
            idx, units = native_trace_units(d, m)
        except Exception as e:
            tr["items"].append({"id": r["id"], "note": "native index read failed: %r" % e})
            continue
        qnames = list(row["trace"]["files"])
        for u, L, F, G in units:
            for qi, qn in enumerate(u.get("questions") or [u["question"]]):
                if qn not in qnames:
                    continue
                k, tl, tf, tg = torch_trace(refdir, row, qnames.index(qn))
                try:
                    if m == "d3u":
                        nl = L[:, qi, :]
                        nf = F[qi]
                        ng = G[qi]
                    else:
                        nl = L[qi] if L.ndim == 3 else L
                        nf = F[qi] if F.ndim > 1 else F
                        ng = G[qi] if G.ndim > 1 else G
                        ng = 30.0 * np.tanh(ng.astype(np.float64) / 30.0)  # torch traces are soft-capped
                    n = {"layers": [x.astype(np.float64).ravel() for x in nl], "final_hidden": nf.astype(np.float64).ravel(),
                         "logits": ng.astype(np.float64).ravel()}
                    t = {"layers": [x.ravel() for x in tl], "final_hidden": tf.ravel(), "logits": tg.ravel()}
                    c = trace_compare.compare_traces(n, t)
                    c.pop("layers_detail", None)
                    rel = [x["rel_l2"] for x in c["layers"]]
                    tr["items"].append({"id": r["id"], "question": qn, "first_jump_layer": c["first_jump_layer"],
                                        "max_rel_l2": c["max_rel_l2"], "min_layer_cosine": c["min_cosine"],
                                        "rel_l2_first/mid/last": [rel[0], rel[len(rel) // 2], rel[-1]],
                                        "final_hidden": c.get("final_hidden"), "logits": c.get("logits")})
                except Exception as e:
                    tr["items"].append({"id": r["id"], "question": qn, "note": "compare failed: %r" % e})
    res["traces"][m] = tr
json.dump(res, open(OUT, "w"), indent=1)
print("wrote", OUT)
