#!/usr/bin/env python3
"""E1: Gemma pass memory from a capacity-growth run (one process).

usage: e1_memory.py --job OUTDIR --grow-id ID [--results R] [--stderr S]
                    [--narrow 8192] [--wide 32768] [--out memory.json]

OUTDIR is the kit job dir (mem.tsv: epoch gtt vram memavail_kib at 1 Hz;
results.jsonl from e1_driver.py; gufo.stderr). The GTT counter is device-wide;
the kit holds the GPU lock, so every change in it is this process's.
  baseline    first mem.tsv sample (before the payload starts)
  P1          GTT after each narrow-tier request (weights + narrow workspace)
  P2          GTT after the growth request and after each later request
  weights     the "gemma weights uploaded: bytes=" log line
  transient   P2 - baseline - weights: the wide workspace plus whatever the HIP
              runtime and module keep (an upper bound for the pass alone)
  R           P1 - baseline - weights - PassBytes(narrow): capacity-independent
  pass (two-point)  P2 - baseline - weights - R = (P2 - P1) + PassBytes(narrow)
  growth      P2 - P1, against PassBytes(wide) - PassBytes(narrow)
  peak        max GTT sampled during the growth request, minus P2
Stdlib only; run with -I.
"""
import argparse, json, re, sys

MIB = 1 << 20
GIB = 1 << 30


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--grow-id", required=True)
    ap.add_argument("--results", help="default OUTDIR/results.jsonl")
    ap.add_argument("--stderr", help="default OUTDIR/gufo.stderr")
    ap.add_argument("--narrow", type=int, default=8192)
    ap.add_argument("--wide", type=int, default=32768)
    ap.add_argument("--pass-bytes", type=int, nargs=2, metavar=("NARROW", "WIDE"))
    ap.add_argument("--out")
    a = ap.parse_args()
    mem = []
    for line in open(a.job + "/mem.tsv"):
        f = line.split()
        if len(f) == 4:
            mem.append((float(f[0]), int(f[1]), int(f[2]), int(f[3])))
    rows = [json.loads(l) for l in open(a.results or a.job + "/results.jsonl") if l.strip()]
    log = open(a.stderr or a.job + "/gufo.stderr", errors="replace").read().splitlines()
    uploads = [l for l in log if "gemma weights uploaded" in l]
    reserves = [l for l in log if "gemma pass workspace reserved" in l]
    weights = [int(m.group(1)) for l in uploads for m in [re.search(r"bytes=(\d+)", l)] if m]
    reserved = [(int(m.group(1)), int(m.group(2))) for l in reserves
                for m in [re.search(r"rows=(\d+) bytes=(\d+)", l)] if m]
    pb = dict(reserved)
    if a.pass_bytes:
        pb.setdefault(a.narrow, a.pass_bytes[0])
        pb.setdefault(a.wide, a.pass_bytes[1])
    grow = next(i for i, r in enumerate(rows) if r["id"] == a.grow_id)
    base = mem[0][1]
    p1 = [r["gtt_after"] for r in rows[:grow] if r.get("gtt_after") is not None][1:]
    p2 = [r["gtt_after"] for r in rows[grow:] if r.get("gtt_after") is not None]
    g = rows[grow]
    during = [m[1] for m in mem if g["t0"] <= m[0] <= g["t1"]]
    vram = sorted({m[2] for m in mem})
    res = {
        "baseline_gtt": base, "vram_values": vram[:3] + (["..."] if len(vram) > 3 else []),
        "weights_upload_lines": len(uploads), "weights_bytes": weights,
        "workspace_reserves": reserved,
        "p1_after_narrow_requests": p1, "p2_after_growth_and_later": p2,
        "grow_request": {"id": g["id"], "wall_s": g["wall_s"], "gtt_before": g["gtt_before"],
                         "gtt_after": g["gtt_after"], "samples": len(during),
                         "peak_gtt": max(during) if during else None},
    }
    if p1 and p2 and weights:
        P1, P2 = max(set(p1), key=p1.count), max(set(p2), key=p2.count)
        res["P1"], res["P2"] = P1, P2
        res["p1_stable"] = len(set(p1)) == 1
        res["p2_stable"] = len(set(p2)) == 1
        transient = P2 - base - weights[0]
        res["transient_wide_bytes"] = transient
        res["transient_wide_gib"] = transient / GIB
        res["transient_narrow_bytes"] = P1 - base - weights[0]
        res["growth_bytes"] = P2 - P1
        if a.narrow in pb and a.wide in pb:
            res["pass_bytes"] = {str(a.narrow): pb[a.narrow], str(a.wide): pb[a.wide]}
            want = pb[a.wide] - pb[a.narrow]
            res["growth_minus_passbytes_delta_bytes"] = (P2 - P1) - want
            res["growth_ratio"] = (P2 - P1) / want
            res["transient_vs_passbytes_wide"] = transient / pb[a.wide] - 1
            res["at_most_12_5_gib"] = transient <= 12.5 * GIB
            # Two-point reading: R, the capacity-independent residency beside
            # the weights (HIP runtime, module code, small device tensors), is
            # what the narrow state holds beyond its workspace; the wide pass
            # is then what P2 holds beyond weights and R.
            r = P1 - base - weights[0] - pb[a.narrow]
            pass_wide = P2 - base - weights[0] - r
            res["residency_R_bytes"] = r
            res["pass_wide_two_point_bytes"] = pass_wide
            res["pass_wide_two_point_gib"] = pass_wide / GIB
            res["pass_wide_vs_passbytes"] = pass_wide / pb[a.wide] - 1
            res["pass_wide_within_3pct"] = abs(pass_wide / pb[a.wide] - 1) <= 0.03
            res["pass_wide_at_most_12_5_gib"] = pass_wide <= 12.5 * GIB
        if during:
            res["peak_above_p2_bytes"] = max(during) - P2
    text = json.dumps(res, indent=1)
    if a.out:
        open(a.out, "w").write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
