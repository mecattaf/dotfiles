#!/usr/bin/env python3
"""E5: summarise e5_passes.sh passes of one kit job. CPU only, stdlib only.

usage: e5_summary.py JOB_DIR TAG...
For each TAG (JOB_DIR/TAG.results.jsonl): rows, errors, wall times, the
resident runner's load report (provenance.resident), admission and arena
readings (provenance.memory), per-member plan/run milliseconds and pass bytes,
and peak GTT / minimum MemAvailable from the kit's 1 Hz mem.tsv inside the
pass's time window. Prints one JSON object.
"""
import json, sys


def main():
    job = sys.argv[1]
    mem = []
    try:
        with open(job + "/mem.tsv") as f:
            for line in f:
                p = line.split()
                if len(p) == 4:
                    mem.append((float(p[0]), int(p[1]), int(p[2]), int(p[3])))
    except FileNotFoundError:
        pass
    out = {"job": job, "passes": {}}
    try:
        out["status"] = json.load(open(job + "/status.json"))
    except FileNotFoundError:
        pass
    for tag in sys.argv[2:]:
        rows = [json.loads(l) for l in open(f"{job}/{tag}.results.jsonl") if l.strip()]
        s = {"rows": len(rows)}
        errors = [r["id"] for r in rows if not r.get("response") or "error" in r["response"]]
        s["errors"] = errors
        if rows:
            first, last = rows[0], rows[-1]
            s["spawn_to_first_response_s"] = round(first["t1"] - first["spawn"], 3)
            s["first_wall_s"] = first["wall_s"]
            rest = [r["wall_s"] for r in rows[1:]]
            s["rest_mean_wall_s"] = round(sum(rest) / len(rest), 4) if rest else None
            s["gtt_before_first"] = first["gtt_before"]
            s["gtt_after_first"] = first["gtt_after"]
            s["gtt_after_last"] = last["gtt_after"]
            s["mem_available_kib_after_last"] = last.get("mem_available_kib")
            window = [m for m in mem if first["spawn"] <= m[0] <= last["t1"] + 1]
            if window:
                s["peak_gtt_bytes"] = max(m[1] for m in window)
                s["min_mem_available_kib"] = min(m[3] for m in window)
            prov = (first.get("response") or {}).get("provenance", {})
            s["model"] = (first.get("response") or {}).get("model")
            s["precision"] = prov.get("precision")
            s["settings"] = prov.get("settings")
            s["resident_first"] = prov.get("resident")
            s["resident_last"] = ((last.get("response") or {}).get("provenance", {})).get("resident")
            s["memory_first"] = prov.get("memory")
            s["memory_last"] = ((last.get("response") or {}).get("provenance", {})).get("memory")
            per = []
            for r in rows:
                p = (r.get("response") or {}).get("provenance", {})
                parts = p.get("parts", {})
                per.append({"id": r["id"], "wall_s": r["wall_s"], "coverage": p.get("coverage"),
                            "gtt_after": r["gtt_after"],
                            "parts": {n: {k: v.get(k) for k in ("status", "tokens", "plan_ms", "run_ms", "pass_bytes") if k in v}
                                      for n, v in parts.items()}})
            s["requests"] = per
        out["passes"][tag] = s
    print(json.dumps(out))


if __name__ == "__main__":
    main()
