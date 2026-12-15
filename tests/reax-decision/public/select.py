#!/usr/bin/env python3
"""Deterministic evaluation-set selection from the published REAX 1.4 public run (S2).

Source: decisionmodels/REAX-1.4-decision-index @2dcfac7b, runs/reax14-public-0.3-20261126/results.jsonl.gz
(206,063,520 bytes, sha256 f16a7d8c...2834a). The run carries every request payload, the official mixed answer, the
official per-part probabilities and per-part token counts: it is the release-arithmetic reference.

Third-party benchmark text never enters Git: `build` writes manifests (ids and hashes only) to --manifests and the
request / official-reference JSONL files to --data. `summary` prints aggregate statistics only. Stdlib only.

  select.py summary --run results.jsonl.gz
  select.py build   --run results.jsonl.gz --repo <repo root> --data <dir> --manifests <dir>

Selection (frozen before any native output exists; SEED below is part of the contract):
  hash order  : sha256(SEED + run_id) hex digest ascending
  S-main      : round-robin over catalog_id (ascending) of eligible rows in hash order, eligible = status ok and
                proxy_tokens <= 6000, 860 rows (20 rounds of 43). Prefix-stable: the first 344 (8 rounds, default)
                and the first 172 (4 rounds, minimum) are themselves complete round-robin subsets. If the 860 hold
                fewer than 20 noul (or 20 score) fields, rows are appended (stratum smain-topup) in hash order.
  M           : 12 rows, most questions first (<= 16 questions, <= 4000 proxy tokens, status ok), distinct catalog_id
  L           : 6 rows: the 2 smallest coverage=partial rows, 2 with Gemma tokens in 24k-32k, 2 in 12k-16k
  extra       : 2000 further rows in hash order (proxy_tokens <= 6000), only used for the CPU token-count parity
  P-set       : 15 frozen fixtures + future-reference-request + first 24 S-main rows (proxy_tokens <= 1500)
                + first 4 M rows (proxy_tokens <= 2000) = 44; 6 rows are marked trace.
"""
import argparse, collections, gzip, hashlib, json, os, sys

SEED = "reax14-20261210"
RUN_BYTES = 206063520
RUN_SHA256 = "f16a7d8c8bbe143d9d1484047050c0fd2a992584ea0897ee62726b1f85b2834a"
SMAIN_N, SMAIN_TOKENS = 860, 6000
PREFIX_DEFAULT, PREFIX_MIN = 344, 172
M_N, M_MAXQ, M_MAXTOK = 12, 16, 4000
EXTRA_N = 2000  # token-parity rows beyond S-main/M/L: next rows in hash order (proxy_tokens <= 6000)
PSET_SMAIN, PSET_SMAIN_TOK, PSET_M, PSET_M_TOK = 24, 1500, 4, 2000
SCORE_TYPES = ("score",)


def hkey(run_id):
    return hashlib.sha256((SEED + run_id).encode()).hexdigest()


def gemma_tokens(r):
    parts = r["raw_output"]["parts"]
    for n in ("karpo", "utopia"):
        if parts[n]["status"] == "used":
            return parts[n]["tokens"]
    return None


def d3_tokens(r):
    p = r["raw_output"]["parts"]["d3u"]
    return p["tokens"] if p["status"] == "used" else None


def scan(path):
    """First pass: light per-row index (no payloads kept)."""
    idx = []
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line_no, line in enumerate(f):
            r = json.loads(line)
            qs = r["payload"]["questions"]
            types = collections.Counter(q["type"] for q in qs.values())
            idx.append({
                "line": line_no, "run_id": r["run_id"], "payload_sha256": r["payload_sha256"],
                "catalog_id": r["catalog_id"], "dataset": r["dataset"], "status": r["status"],
                "proxy_tokens": r["proxy_tokens"], "n_questions": len(qs), "types": dict(types),
                "coverage": r["raw_output"]["coverage"], "gemma_tokens": gemma_tokens(r),
                "d3_tokens": d3_tokens(r), "hkey": hkey(r["run_id"]),
                "part_status": {n: p["status"] for n, p in r["raw_output"]["parts"].items()},
            })
    return idx


def quantiles(v):
    v = sorted(v)
    return {k: v[min(len(v) - 1, int(len(v) * q))] for k, q in
            (("min", 0), ("p10", .1), ("p50", .5), ("p90", .9), ("p99", .99), ("max", 1))}


def summarize(idx):
    return {
        "rows": len(idx),
        "status": dict(collections.Counter(r["status"] for r in idx)),
        "coverage": dict(collections.Counter(r["coverage"] for r in idx)),
        "part_status_counts": dict(collections.Counter(f"{n}:{s}" for r in idx for n, s in r["part_status"].items())),
        "catalogs": len({r["catalog_id"] for r in idx}),
        "rows_per_catalog": {str(k): v for k, v in sorted(collections.Counter(r["catalog_id"] for r in idx).items())},
        "question_types": dict(collections.Counter(t for r in idx for t, n in r["types"].items() for _ in range(n))),
        "questions_per_row": quantiles([r["n_questions"] for r in idx]),
        "proxy_tokens": quantiles([r["proxy_tokens"] for r in idx]),
        "proxy_tokens_le_6000": sum(r["proxy_tokens"] <= SMAIN_TOKENS for r in idx),
        "gemma_tokens": quantiles([r["gemma_tokens"] for r in idx if r["gemma_tokens"] is not None]),
        "d3_tokens": quantiles([r["d3_tokens"] for r in idx if r["d3_tokens"] is not None]),
    }


def select_sets(idx, fixtures, future_request):
    ok = [r for r in idx if r["status"] == "ok"]
    by_cat = collections.defaultdict(list)
    for r in sorted((r for r in ok if r["proxy_tokens"] <= SMAIN_TOKENS), key=lambda r: r["hkey"]):
        by_cat[r["catalog_id"]].append(r)
    cats = sorted(by_cat)
    smain, rnd = [], 0
    while len(smain) < SMAIN_N:
        got = False
        for c in cats:
            if rnd < len(by_cat[c]) and len(smain) < SMAIN_N:
                smain.append(by_cat[c][rnd]); got = True
        rnd += 1
        if not got:
            break
    seen = {r["run_id"] for r in smain}
    nfield = lambda rows, t: sum(r["types"].get(t, 0) for r in rows)
    topup = []
    for t in ("noul",) + SCORE_TYPES:
        if not any(r["types"].get(t) for r in idx):
            continue  # the suite has no such field type
        for r in sorted((r for r in by_cat_flat(by_cat) if r["types"].get(t)), key=lambda r: r["hkey"]):
            if nfield(smain + topup, t) >= 20:
                break
            if r["run_id"] not in seen:
                topup.append(r); seen.add(r["run_id"])
    # M
    m, mcats = [], set()
    for r in sorted((r for r in ok if r["n_questions"] <= M_MAXQ and r["proxy_tokens"] <= M_MAXTOK),
                    key=lambda r: (-r["n_questions"], r["hkey"])):
        if r["catalog_id"] not in mcats and len(m) < M_N:
            m.append(r); mcats.add(r["catalog_id"])
    # L
    part = sorted((r for r in idx if r["coverage"] == "partial"), key=lambda r: (r["proxy_tokens"], r["hkey"]))[:2]
    def band(lo, hi, taken):
        out, cs = [], set()
        for r in sorted((r for r in ok if r["coverage"] == "all" and r["gemma_tokens"] is not None
                         and lo <= r["gemma_tokens"] <= hi), key=lambda r: r["hkey"]):
            if r["catalog_id"] not in cs and r["run_id"] not in taken:
                out.append(r); cs.add(r["catalog_id"])
            if len(out) == 2:
                break
        return out
    big = band(24000, 32000, set())
    mid = band(12000, 16000, set())
    l = part + big + mid
    used = {r["run_id"] for r in smain + topup + m + l}
    extra = [r for r in sorted(ok, key=lambda r: r["hkey"]) if r["proxy_tokens"] <= SMAIN_TOKENS and r["run_id"] not in used][:EXTRA_N]
    return smain, topup, m, l, extra


def by_cat_flat(by_cat):
    return [r for rows in by_cat.values() for r in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["summary", "build"])
    ap.add_argument("--run", required=True)
    ap.add_argument("--repo")
    ap.add_argument("--data")
    ap.add_argument("--manifests")
    a = ap.parse_args()
    size = os.path.getsize(a.run)
    h = hashlib.sha256()
    with open(a.run, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    if size != RUN_BYTES or h.hexdigest() != RUN_SHA256:
        sys.exit(f"run file mismatch: {size} {h.hexdigest()}")
    idx = scan(a.run)
    summ = summarize(idx)
    if a.cmd == "summary":
        print(json.dumps(summ, indent=1)); return

    fx = json.load(open(os.path.join(a.repo, "tests/reax-decision/fixtures.json")))["fixtures"]
    fut = json.load(open(os.path.join(a.repo, "pkgs/gufo-extensions/reax/preparation/reference/future-reference-request.json")))
    smain, topup, m, l, extra = select_sets(idx, fx, fut)
    smain_all = smain + topup

    # P-set
    p_smain = [r for r in smain if r["proxy_tokens"] <= PSET_SMAIN_TOK][:PSET_SMAIN]
    p_m = [r for r in m if r["proxy_tokens"] <= PSET_M_TOK][:PSET_M]
    pset = [("fixture", f["id"], f["request"]) for f in fx] + [("reference", "future-reference-request", fut)]
    pset_rows = [r for r in p_smain] + [r for r in p_m]
    # trace marks: reference request, one choice, one noul, one score (none in the suite), one BANKING77, one multi
    trace = {"future-reference-request"}
    trace_why = {"future-reference-request": "two-question reference request"}
    def first(pred, rows):
        for r in rows:
            if pred(r) and r["run_id"] not in trace:
                return r["run_id"]
    c = first(lambda r: set(r["types"]) == {"choice"} and r["n_questions"] == 1, p_smain)
    n = first(lambda r: "noul" in r["types"], p_smain + p_m + smain_all)
    mq = first(lambda r: r["n_questions"] > 1, p_m + p_smain)
    for rid, why in ((c, "single choice"), (n, "noul"), (mq, "multi-question row")):
        if rid:
            trace.add(rid); trace_why[rid] = why
    trace.add(fx[0]["id"]); trace_why[fx[0]["id"]] = "BANKING77 fixture"
    have_score = any(r["types"].get(t) for r in idx for t in SCORE_TYPES)

    os.makedirs(a.manifests, exist_ok=True); os.makedirs(a.data, exist_ok=True)

    def mrow(order, r, stratum):
        return {"order": order, "run_id": r["run_id"], "payload_sha256": r["payload_sha256"],
                "catalog_id": r["catalog_id"], "stratum": stratum, "proxy_tokens": r["proxy_tokens"],
                "n_questions": r["n_questions"], "coverage": r["coverage"], "trace": r["run_id"] in trace}
    manifests = {
        "smain": [mrow(i, r, "smain" if i < len(smain) else "smain-topup") for i, r in enumerate(smain_all)],
        "m": [mrow(i, r, "m") for i, r in enumerate(m)],
        "l": [mrow(i, r, "l-" + ("partial" if r["coverage"] == "partial" else "gemma24k-32k" if r["gemma_tokens"] >= 24000 else "gemma12k-16k")) for i, r in enumerate(l)],
    }
    manifests["extra"] = [mrow(i, r, "parity-extra") for i, r in enumerate(extra)]
    pm = []
    for i, (kind, pid, req) in enumerate(pset):
        pm.append({"order": i, "run_id": pid, "payload_sha256": hashlib.sha256(json.dumps(req, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                   "catalog_id": None, "stratum": "pset-" + kind, "proxy_tokens": None, "trace": pid in trace})
    for r in p_smain: pm.append(mrow(len(pm), r, "pset-smain"))
    for r in p_m: pm.append(mrow(len(pm), r, "pset-m"))
    manifests["pset"] = pm

    # second pass: write request / official JSONL (data dir only)
    want = collections.defaultdict(list)  # run_id -> [(set, order)]
    for name, rows in manifests.items():
        for row in rows:
            want[row["run_id"]].append((name, row["order"]))
    rec = {name: {} for name in manifests}
    with gzip.open(a.run, "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["run_id"] in want:
                for name, order in want[r["run_id"]]:
                    rec[name][order] = r
    fixture_payload = {f["id"]: f["request"] for f in fx}; fixture_payload["future-reference-request"] = fut
    # a fixture identical to a published row inherits that row's official reference
    canon = lambda p: json.dumps(p, sort_keys=True, separators=(",", ":"))
    fixture_match = {}
    fkeys = {canon(p): pid for pid, p in fixture_payload.items()}
    with gzip.open(a.run, "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            pid = fkeys.get(canon(r["payload"]))
            if pid:
                fixture_match[pid] = r
    def official(r):
        ro = r["raw_output"]
        return {"id": r["run_id"], "payload_sha256": r["payload_sha256"], "response": r["response"],
                "part_probabilities": ro["part_probabilities"], "parts": ro["parts"], "coverage": ro["coverage"],
                "weights_used": ro["weights_used"], "weights_config": ro["weights_config"]}
    for name, rows in manifests.items():
        with open(os.path.join(a.data, f"{name}.requests.jsonl"), "w") as rq, \
             open(os.path.join(a.data, f"{name}.official.jsonl"), "w") as of:
            for row in rows:
                rid = row["run_id"]
                if rid in fixture_payload:
                    rq.write(json.dumps({"id": rid, "stratum": row["stratum"], "trace": row["trace"], "request": fixture_payload[rid]}) + "\n")
                    mt = fixture_match.get(rid)
                    of.write(json.dumps(dict(official(mt), id=rid) if mt else {"id": rid, "official": None}) + "\n")
                else:
                    r = rec[name][row["order"]]
                    rq.write(json.dumps({"id": rid, "stratum": row["stratum"], "trace": row["trace"], "request": r["payload"]}) + "\n")
                    of.write(json.dumps(official(r)) + "\n")
    out = {
        "schema": "reax-public-selection/1", "seed": SEED,
        "source": {"dataset": "decisionmodels/REAX-1.4-decision-index", "revision": "2dcfac7b6778593807be40bcfb35b9778dc38d84",
                   "file": "runs/reax14-public-0.3-20261126/results.jsonl.gz", "bytes": RUN_BYTES, "sha256": RUN_SHA256},
        "run_summary": summ,
        "sets": {k: len(v) for k, v in manifests.items()},
        "smain": {"prefix_default": PREFIX_DEFAULT, "prefix_minimum": PREFIX_MIN,
                  "topup_rows": len(topup), "noul_fields": sum(r["types"].get("noul", 0) for r in smain_all),
                  "score_fields": 0 if not have_score else sum(r["types"].get("score", 0) for r in smain_all),
                  "score_note": "the published suite has only choice and noul question types; no score fields exist" if not have_score else ""},
        "trace_requests": {k: trace_why[k] for k in sorted(trace_why)},
        "fixtures_matching_published_rows": sorted(fixture_match),
        "note": "manifests hold ids and hashes only; request and official JSONL live in --data, never in Git",
    }
    json.dump(out, open(os.path.join(a.manifests, "selection-summary.json"), "w"), indent=1, sort_keys=True)
    for name, rows in manifests.items():
        json.dump(rows, open(os.path.join(a.manifests, f"{name}.manifest.json"), "w"), indent=0, sort_keys=True)
    print(json.dumps({k: out[k] for k in ("sets", "smain", "trace_requests", "fixtures_matching_published_rows")}, indent=1))


if __name__ == "__main__":
    main()
