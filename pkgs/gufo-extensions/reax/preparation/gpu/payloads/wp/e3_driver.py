#!/usr/bin/env python3
"""E3 driver: phases of requests through one `gufo decide --jsonl` process,
with GTT/MemAvailable marks between them (dev qualification, stdlib only).

usage: e3_driver.py --out PREFIX [--wait-load] [--settle S]
                    --phase NAME=REQUESTS.jsonl [--phase ...] -- <gufo decide ... --jsonl>
Request lines are JSON objects with a top-level "id" that is stripped before
sending. Writes PREFIX.jsonl ({phase,id,wall_s,gtt_after,response}),
PREFIX.events.json (marks) and PREFIX.stderr.
--wait-load waits, before the first request, until GTT has risen above 4 GiB
and held within 32 MiB for 4 s: the eagerly loaded weights, no workspace yet.
"""
import argparse, json, subprocess, sys, time

GTT = "/sys/class/drm/card1/device/mem_info_gtt_used"

def gtt():
    with open(GTT) as f:
        return int(f.read())

def avail_kib():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1])
    return -1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--phase", action="append", default=[])
    ap.add_argument("--wait-load", action="store_true")
    ap.add_argument("--settle", type=float, default=2.0)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    phases = []
    for spec in a.phase:
        name, _, path = spec.partition("=")
        with open(path) as f:
            phases.append((name, [json.loads(l) for l in f if l.strip()]))
    events = []
    t0 = time.time()
    def mark(name, **extra):
        e = {"t": round(time.time() - t0, 3), "event": name, "gtt": gtt(),
             "avail_kib": avail_kib()}
        e.update(extra)
        events.append(e)
        print(f"{e['t']:9.1f} {name} gtt={e['gtt'] / 2**30:.3f}GiB", file=sys.stderr, flush=True)
    mark("start")
    err = open(a.out + ".stderr", "w")
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=err, text=True, bufsize=1)
    rc = 0
    if a.wait_load:
        samples = []
        deadline = time.time() + 900
        while time.time() < deadline and p.poll() is None:
            samples.append(gtt())
            samples = samples[-9:]
            if (len(samples) == 9 and samples[-1] > 4 * 2**30
                    and max(samples) - min(samples) <= 32 * 2**20):
                break
            time.sleep(0.5)
        else:
            mark("load-wait-failed", alive=p.poll() is None)
            rc = 4
        if rc == 0:
            mark("weights-loaded")
    with open(a.out + ".jsonl", "w") as out:
        for name, reqs in phases:
            if rc:
                break
            mark("before:" + name)
            peak = 0
            for r in reqs:
                rid = r.get("id")
                body = {k: v for k, v in r.items() if k != "id"}
                t = time.perf_counter()
                try:
                    p.stdin.write(json.dumps(body, ensure_ascii=False) + "\n")
                    p.stdin.flush()
                except BrokenPipeError:
                    rc = 3
                    break
                raw = p.stdout.readline()
                wall = time.perf_counter() - t
                g = gtt()
                peak = max(peak, g)
                if not raw:
                    print(f"gufo closed output at {rid}", file=sys.stderr)
                    rc = 3
                    break
                try:
                    resp = json.loads(raw)
                except Exception:
                    resp = None
                out.write(json.dumps({"phase": name, "id": rid, "wall_s": round(wall, 4),
                                      "gtt_after": g, "response": resp,
                                      "raw": None if resp is not None else raw},
                                     ensure_ascii=False) + "\n")
                out.flush()
            time.sleep(a.settle)
            mark("after:" + name, peak_after_request=peak)
    try:
        p.stdin.close()
    except Exception:
        pass
    prc = p.wait()
    time.sleep(a.settle)
    mark("exit", rc=prc)
    with open(a.out + ".events.json", "w") as f:
        json.dump({"cmd": cmd, "rc": rc or prc, "events": events}, f, indent=1)
    return rc or prc

sys.exit(main())
