#!/usr/bin/env python3
"""E5: wait for a `gufo serve decision` worker, then POST {id, request} rows to /v1/systemone.

Rows are written like e5_driver.py's (id, wall_s, t0, t1, gtt_before, gtt_after,
mem_available_kib, response), plus http_status. The first row is sent once more
at the end with "repeat": true. Line 1 of --out is a {"meta": ...} record with
the time to /ready and the GTT counter there. Stdlib only.
usage: e5_serve_client.py --base http://127.0.0.1:PORT --model ID --requests in.jsonl --out out.jsonl --server-pid PID
"""
import argparse, json, os, sys, time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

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


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--requests", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--server-pid", type=int, required=True)
    ap.add_argument("--ready-timeout", type=float, default=300)
    a = ap.parse_args()
    with open(a.requests) as f:
        reqs = [json.loads(line) for line in f if line.strip()]
    start = time.time()
    g0 = gtt()
    ready = None
    while time.time() - start < a.ready_timeout:
        try:
            with urlopen(a.base + "/ready", timeout=5) as r:
                if r.status == 200:
                    ready = r.read().decode()
                    break
        except Exception:
            pass
        if not alive(a.server_pid):
            print("worker exited before /ready", file=sys.stderr)
            return 3
        time.sleep(1)
    if ready is None:
        print("worker never became ready", file=sys.stderr)
        return 3
    rc = 0
    with open(a.out, "w") as out:
        out.write(json.dumps({"meta": {"spawn": round(start, 3), "ready_s": round(time.time() - start, 3),
                                       "gtt_before_spawn": g0, "gtt_at_ready": gtt(),
                                       "mem_available_kib_at_ready": avail(), "ready": ready}}) + "\n")
        out.flush()
        todo = [(i, r, False) for i, r in enumerate(reqs)] + [(len(reqs), reqs[0], True)]
        for seq, r, repeat in todo:
            body = dict(r["request"], model=a.model)
            row = {"seq": seq, "id": r["id"], "repeat": repeat, "gtt_before": gtt(), "t0": round(time.time(), 3)}
            t = time.perf_counter()
            try:
                req = Request(a.base + "/v1/systemone", data=json.dumps(body, ensure_ascii=False).encode(),
                              headers={"Content-Type": "application/json"})
                with urlopen(req, timeout=1800) as resp:
                    row["http_status"] = resp.status
                    raw = resp.read().decode()
                row["response"] = json.loads(raw)
            except HTTPError as e:
                row["http_status"] = e.code
                row["error"] = e.read().decode(errors="replace")[:2000]
                rc = 4
            except Exception as e:
                row["error"] = repr(e)
                rc = 4
            row["wall_s"] = round(time.perf_counter() - t, 4)
            row["t1"] = round(time.time(), 3)
            row["gtt_after"] = gtt()
            row["mem_available_kib"] = avail()
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
    return rc


if __name__ == "__main__":
    sys.exit(main())
