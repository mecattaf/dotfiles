#!/usr/bin/env python3
"""Feed one request per line into `gufo decide --jsonl`, record per-request wall time.

usage: decide_driver.py --requests in.jsonl --out results.jsonl -- <gufo decide ...> --jsonl
Input lines: JSON objects; an optional top-level "id" names the request (else the 0-based line
index), the object minus "id" is sent only if --strip-id is given, else sent as is.
Output lines: {"id","wall_s","response","raw"}; flushed per request. Resume skips ids already in --out.
Stdlib only.
"""
import argparse, json, subprocess, sys, time

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--strip-id", action="store_true")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("missing gufo command")
    done = set()
    try:
        with open(a.out) as f:
            for line in f:
                try: done.add(json.loads(line)["id"])
                except Exception: pass
    except FileNotFoundError:
        pass
    reqs = []
    with open(a.requests) as f:
        for i, line in enumerate(f):
            if line.strip():
                r = json.loads(line)
                rid = r.get("id", i) if isinstance(r, dict) else i
                reqs.append((rid, r))
    todo = [(i, r) for i, r in reqs if i not in done]
    print(f"{len(reqs)} requests, {len(done)} done, {len(todo)} to run", file=sys.stderr, flush=True)
    if not todo:
        return 0
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    rc = 0
    with open(a.out, "a") as out:
        for rid, r in todo:
            body = {k: v for k, v in r.items() if k != "id"} if a.strip_id and isinstance(r, dict) else r
            t = time.perf_counter()
            try:
                p.stdin.write(json.dumps(body, ensure_ascii=False) + "\n"); p.stdin.flush()
            except BrokenPipeError:
                rc = 3; break
            raw = p.stdout.readline()
            wall = time.perf_counter() - t
            if not raw:
                print(f"gufo closed output at id {rid}", file=sys.stderr); rc = 3; break
            try: resp = json.loads(raw)
            except Exception: resp = None
            out.write(json.dumps({"id": rid, "wall_s": round(wall, 4), "response": resp,
                                  "raw": None if resp is not None else raw}, ensure_ascii=False) + "\n")
            out.flush()
    try: p.stdin.close()
    except Exception: pass
    prc = p.wait()
    return rc or prc

sys.exit(main())
