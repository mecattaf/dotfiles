#!/usr/bin/env python3
"""E5 (from e1_driver.py): feed {id, request} lines into `gufo decide --jsonl` one at a time.

Like decide_driver.py (always strips "id"), and also records each request's
epoch start/end and the GTT counter before and after it, so pass memory can be
read against the kit's 1 Hz mem.tsv, the host's 1-minute load average, the
process spawn time (the first request's t0 - spawn is not the load: the
resident runner loads when it is created, at the first request) and
MemAvailable after each request. Resume skips rows already in --out.
usage: e5_driver.py --requests in.jsonl --out results.jsonl -- <gufo decide ... --jsonl>
Stdlib only.
"""
import argparse, json, os, subprocess, sys, time

GTT = "/sys/class/drm/card1/device/mem_info_gtt_used"


def gtt():
    try:
        with open(GTT) as f:
            return int(f.read().strip())
    except OSError:
        return None


def avail():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("missing gufo command")
    done = set()
    try:
        with open(a.out) as f:
            for line in f:
                try:
                    done.add(json.loads(line)["seq"])
                except Exception:
                    pass
    except FileNotFoundError:
        pass
    reqs = []
    with open(a.requests) as f:
        for line in f:
            if line.strip():
                reqs.append(json.loads(line))
    todo = [(i, r) for i, r in enumerate(reqs) if i not in done]
    print(f"{len(reqs)} requests, {len(done)} done, {len(todo)} to run, gtt0={gtt()}",
          file=sys.stderr, flush=True)
    if not todo:
        return 0
    spawn = time.time()
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    rc = 0
    with open(a.out, "a") as out:
        for seq, r in todo:
            body = r["request"]
            g0 = gtt()
            load = os.getloadavg()[0]
            t0 = time.time()
            t = time.perf_counter()
            try:
                p.stdin.write(json.dumps(body, ensure_ascii=False) + "\n")
                p.stdin.flush()
            except BrokenPipeError:
                rc = 3
                break
            raw = p.stdout.readline()
            wall = time.perf_counter() - t
            t1 = time.time()
            g1 = gtt()
            if not raw:
                print(f"gufo closed output at {r['id']}", file=sys.stderr)
                rc = 3
                break
            try:
                resp = json.loads(raw)
            except Exception:
                resp = None
            out.write(json.dumps({"seq": seq, "id": r["id"], "wall_s": round(wall, 4),
                                  "t0": round(t0, 3), "t1": round(t1, 3),
                                  "gtt_before": g0, "gtt_after": g1, "loadavg1": round(load, 2),
                                  "spawn": round(spawn, 3), "mem_available_kib": avail(),
                                  "response": resp,
                                  "raw": None if resp is not None else raw},
                                 ensure_ascii=False) + "\n")
            out.flush()
    try:
        p.stdin.close()
    except Exception:
        pass
    prc = p.wait()
    print(f"gufo rc={prc} gtt_end={gtt()}", file=sys.stderr, flush=True)
    return rc or prc


if __name__ == "__main__":
    sys.exit(main())
