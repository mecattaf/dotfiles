#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Per-layer comparison of native and Torch residual traces (needs numpy).

Trace files (either side):
  * JSON in the native schema ``reax-d3-layer-trace-v1``:
    {"layers":[{"layer":i,"question_residuals":[flat floats]}...],
     "logits":[[...]...], optional "final_hidden":[...]}
  * .npz with ``layers`` (L x ...) or layer_000.. arrays, optional
    ``final_hidden`` and ``logits``.
Layer arrays are flattened; both sides must have the same layer count and sizes.

Per layer: relative L2 error ||n - t|| / ||t|| and cosine. The error increment
is rel_l2[i] - rel_l2[i-1]; the first jump layer is the first i whose increment
exceeds ``jump_factor`` (3) times the median of the positive increments (floored
at 1e-12). Exit status 1 when a jump exists or final-hidden cosine < --min-cos.
"""
import argparse
import json
import sys


def _np():
    import numpy
    return numpy


def load_trace(path):
    np = _np()
    if str(path).endswith(".npz"):
        z = np.load(path)
        if "layers" in z:
            layers = [np.asarray(x, dtype=np.float64).ravel() for x in z["layers"]]
        else:
            names = sorted(k for k in z.files if k.startswith("layer_"))
            layers = [np.asarray(z[k], dtype=np.float64).ravel() for k in names]
        return {"layers": layers,
                "final_hidden": np.asarray(z["final_hidden"], dtype=np.float64).ravel() if "final_hidden" in z else None,
                "logits": np.asarray(z["logits"], dtype=np.float64).ravel() if "logits" in z else None}
    with open(path) as f:
        d = json.load(f)
    if "layers" not in d:
        raise ValueError("trace JSON has no layers")
    ls = sorted(d["layers"], key=lambda x: x["layer"])
    return {"layers": [np.asarray(x["question_residuals"], dtype=np.float64).ravel() for x in ls],
            "final_hidden": np.asarray(d["final_hidden"], dtype=np.float64).ravel() if d.get("final_hidden") is not None else None,
            "logits": np.asarray(d["logits"], dtype=np.float64).ravel() if d.get("logits") is not None else None}


def rel_l2_cos(n, t):
    np = _np()
    tn = float(np.linalg.norm(t))
    nn = float(np.linalg.norm(n))
    rel = float(np.linalg.norm(n - t) / tn) if tn > 0 else (0.0 if nn == 0 else float("inf"))
    cos = float(np.dot(n, t) / (nn * tn)) if nn > 0 and tn > 0 else (1.0 if nn == tn else 0.0)
    return rel, cos


def compare_traces(native, torch, jump_factor=3.0):
    np = _np()
    if len(native["layers"]) != len(torch["layers"]):
        raise ValueError("layer count differs: %d vs %d" % (len(native["layers"]), len(torch["layers"])))
    rows = []
    for i, (n, t) in enumerate(zip(native["layers"], torch["layers"])):
        if n.shape != t.shape:
            raise ValueError("layer %d size differs: %s vs %s" % (i, n.shape, t.shape))
        rel, cos = rel_l2_cos(n, t)
        rows.append({"layer": i, "rel_l2": rel, "cosine": cos})
    rel = [r["rel_l2"] for r in rows]
    inc = [rel[0]] + [rel[i] - rel[i - 1] for i in range(1, len(rel))]
    pos = [x for x in inc if x > 0]
    median = float(np.median(pos)) if pos else 0.0
    base = max(median, 1e-12)
    first = None
    for i, x in enumerate(inc):
        rows[i]["increment"] = x
        if first is None and x > jump_factor * base:
            first = i
    out = {"layers": rows, "median_positive_increment": median, "jump_factor": jump_factor,
           "first_jump_layer": first, "max_rel_l2": max(rel) if rel else None,
           "min_cosine": min(r["cosine"] for r in rows) if rows else None}
    for key in ("final_hidden", "logits"):
        if native.get(key) is not None and torch.get(key) is not None:
            if native[key].shape != torch[key].shape:
                raise ValueError("%s size differs" % key)
            r, c = rel_l2_cos(native[key], torch[key])
            d = np.abs(native[key] - torch[key])
            out[key] = {"rel_l2": r, "cosine": c, "max_abs_delta": float(d.max()) if d.size else 0.0,
                        "mean_abs_delta": float(d.mean()) if d.size else 0.0}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--native", required=True)
    ap.add_argument("--torch", required=True)
    ap.add_argument("--jump-factor", type=float, default=3.0)
    ap.add_argument("--min-final-cosine", type=float, default=0.995)
    ap.add_argument("--json-out")
    a = ap.parse_args(argv)
    try:
        res = compare_traces(load_trace(a.native), load_trace(a.torch), a.jump_factor)
    except (OSError, ValueError, KeyError, ImportError) as e:
        print("trace_compare.py: %s" % e, file=sys.stderr)
        return 2
    res["min_final_cosine"] = a.min_final_cosine
    fh = res.get("final_hidden")
    ok = res["first_jump_layer"] is None and (fh is None or fh["cosine"] >= a.min_final_cosine)
    res["pass"] = ok
    text = json.dumps(res, indent=1, sort_keys=True)
    if a.json_out:
        with open(a.json_out, "w") as f:
            f.write(text + "\n")
    else:
        print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
