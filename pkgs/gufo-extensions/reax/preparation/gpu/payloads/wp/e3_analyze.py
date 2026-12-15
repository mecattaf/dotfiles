#!/usr/bin/env python3
"""Summarise one E3 GPU job directory (numbers and row ids only).

usage: e3_analyze.py OUT_DIR MODE [BASELINE_JSONL] > summary.json
BASELINE_JSONL: an as-built results file ({id, response}) used when the job
ran with SKIP_ASBUILT=1. For MODE=growth the grow row is also compared with
the as-built G2b S-main output for the same id.
"""
import json, os, re, statistics, sys

GIB = 2 ** 30

def load(path):
    rows = []
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                if line.strip():
                    rows.append(json.loads(line))
    return rows

def key(resp):
    """What must be bit-identical: answers and per-part probabilities."""
    if resp is None:
        return None
    prov = resp.get("provenance", {})
    return json.dumps({"answers": resp.get("answers"), "error": resp.get("error"),
                       "part": prov.get("part_probabilities")}, sort_keys=True)

def compare(a_rows, b_rows):
    a = {r["id"]: key(r.get("response")) for r in a_rows}
    out = {"compared": 0, "equal": 0, "different": [], "missing": [], "errors": []}
    for r in b_rows:
        rid = r["id"]
        resp = r.get("response") or {}
        if "error" in resp:
            out["errors"].append(rid)
        if rid not in a:
            out["missing"].append(rid)
            continue
        out["compared"] += 1
        if a[rid] is not None and a[rid] == key(resp):
            out["equal"] += 1
        else:
            out["different"].append(rid)
    return out

def timing(rows, stderr_path):
    walls = [r["wall_s"] for r in rows]
    ms = []
    if os.path.exists(stderr_path):
        ms = [float(m.group(1)) for m in re.finditer(r"Decision: ([0-9.]+) ms",
                                                      open(stderr_path).read())]
    steady = walls[1:]
    return {"requests": len(walls), "first_wall_s": walls[0] if walls else None,
            "steady_mean_wall_s": round(statistics.mean(steady), 4) if steady else None,
            "steady_mean_decision_s": round(statistics.mean(ms[1:]) / 1000, 4) if len(ms) > 1 else None,
            "all_mean_decision_s": round(statistics.mean(ms) / 1000, 4) if ms else None}

def resident(rows):
    seen = []
    for r in rows:
        res = ((r.get("response") or {}).get("provenance") or {}).get("resident")
        if res:
            seen.append({"id": r["id"], "phase": r.get("phase"), **res})
    return seen

def memory(events_path, res):
    if not os.path.exists(events_path):
        return None
    ev = {e["event"]: e for e in json.load(open(events_path))["events"]}
    out = {"events_gib": {k: round(v["gtt"] / GIB, 4) for k, v in ev.items()}}
    w = ev.get("weights-loaded")
    if w is None:
        return out
    out["weights_gtt_bytes"] = w["gtt"]
    if res:
        out["resident_bytes"] = res[0].get("resident_bytes")
    by_cap = {}
    for r in res:
        by_cap.setdefault(r["capacity_tokens"], r["pass_bytes"])
    checks = []
    for name, e in ev.items():
        if not name.startswith("after:"):
            continue
        phase = name[6:]
        caps = [r for r in res if r.get("phase") == phase]
        if not caps:
            continue
        cap = caps[-1]["capacity_tokens"]
        transient = e["gtt"] - w["gtt"]
        peak_transient = e.get("peak_after_request", e["gtt"]) - w["gtt"]
        pb = by_cap[cap]
        checks.append({"phase": phase, "capacity_tokens": cap, "pass_bytes": pb,
                       "pass_gib": round(pb / GIB, 4),
                       "transient_gtt_bytes": transient,
                       "transient_gib": round(transient / GIB, 4),
                       "peak_transient_gib": round(peak_transient / GIB, 4),
                       "pass_over_transient": round(pb / transient, 5) if transient else None})
    out["pass_vs_gtt"] = checks
    return out

def main():
    d, mode = sys.argv[1], sys.argv[2]
    base = sys.argv[3] if len(sys.argv) > 3 else None
    a = load(f"{d}/asbuilt.jsonl") or load(base or "/nonexistent")
    b = load(f"{d}/e3.jsonl")
    phases = {}
    for r in b:
        phases.setdefault(r.get("phase"), []).append(r)
    s = {"dir": d, "mode": mode, "baseline": f"{d}/asbuilt.jsonl" if os.path.exists(f"{d}/asbuilt.jsonl") else base}
    s["bitwise"] = {ph: compare(a, rows) for ph, rows in phases.items() if ph != "grow"}
    if mode == "growth":
        small = {r["id"]: key(r["response"]) for r in phases.get("small", [])}
        same = [r["id"] for r in phases.get("pset", []) if r["id"] in small and small[r["id"]] == key(r["response"])]
        s["small_8192_vs_pset_24576_same_process"] = {"compared": len([r for r in phases.get("pset", []) if r["id"] in small]), "equal": len(same)}
        g2b = load("/tmp/reax-gpu-qualification/refs/native-smain-d3u-d3u-q8/results.jsonl")
        s["grow_vs_g2b_context_12288"] = compare(g2b, phases.get("grow", []))
    res = resident(b)
    s["resident"] = {"engine_loads": sorted({r.get("engine_loads") for r in res}),
                     "workspace_reserves_final": res[-1].get("workspace_reserves") if res else None,
                     "capacity_by_phase": {ph: sorted({r["capacity_tokens"] for r in res if r["phase"] == ph}) for ph in phases},
                     "resident_bytes": res[0].get("resident_bytes") if res else None}
    s["timing"] = {"asbuilt": timing(a, f"{d}/asbuilt.stderr") if os.path.exists(f"{d}/asbuilt.jsonl") else None}
    for ph, rows in phases.items():
        s["timing"]["e3:" + ph] = timing(rows, "/nonexistent")
    s["timing"]["e3_process_decision"] = timing(b, f"{d}/e3.stderr")
    s["memory"] = memory(f"{d}/e3.events.json", res)
    if os.path.exists(f"{d}/asbuilt.events.json"):
        s["memory_asbuilt_events_gib"] = {e["event"]: round(e["gtt"] / GIB, 4) for e in json.load(open(f"{d}/asbuilt.events.json"))["events"]}
    tok = {}
    for r in b:
        p = (((r.get("response") or {}).get("provenance") or {}).get("parts") or {}).get("d3u") or {}
        if "tokens" in p:
            tok[r["id"]] = p["tokens"]
    if mode in ("chunk", "growth"):
        s["d3_tokens"] = {k: v for k, v in tok.items() if v > 8192}
    status = json.load(open(f"{d}/status.json")) if os.path.exists(f"{d}/status.json") else None
    s["status"] = status
    json.dump(s, sys.stdout, indent=1)
    print()

main()
