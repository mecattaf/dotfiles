#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Torch emulation of REAX 1.4's released Karpo NVFP4 activation quantizer (W4A4 input side).

Semantics are those of reaxlabs/reax-engine@2cccfee6 engine/fp4_triton.py `_quant16` /
`nvfp4_quant_static`, as called by engine/nv4_ct.py `Nvfp4Linear.forward` with the STATIC
calibrated global scale g = 1 / input_global_scale (F32, inverted once):

  s8   = E4M3_RNE(min(bamax / (6 * g), 448))          per 16-element block, computed at run time
  sf   = max(s8 * g, 1e-30)
  q    = clamp(v / sf, -6, 6)                           IEEE F32 division
  code = E2M1 thresholds (>0.25, >=0.75, >1.25, >=1.75, >2.5, >=3.5, >5.0) | (q < 0) << 3
  x~   = (E2M1[code] * s8) * g                          the value the FP4 GEMM multiplies (g in its epilogue)

Only plain F32 tensor operations are used (no float8/float4 dtypes, no Triton), so the same code
runs on CPU and on ROCm. Because GPU division/rounding modes must not be assumed, `self_test`
replays the 32 static goldens (28,256 BF16 inputs; preparation/nvfp4/tests/static-goldens.json,
generated from the author's code) on the target device and requires every code, scale byte and
decoded F32 bit to match before a model run may use the emulation.

This is an emulation of activation ROUNDING only. It does not reproduce the Blackwell FP4 MMA,
its accumulation order, or weight products in FP4; callers state what GEMM they pair it with.
CLI (CPU): `python3 nvfp4_torch_emulation.py --goldens <static-goldens.json>` runs the self-test
and a randomized comparison with the NumPy oracle tools/nvfp4_reference.py.
"""
from __future__ import annotations

import json
from pathlib import Path

E2M1_VALUES = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0)


def e4m3_table(torch, device):
    """Non-negative finite E4M3FN values for codes 0..126 (subnormals included), ascending, F32."""
    vals = []
    for b in range(127):
        e, m = (b >> 3) & 15, b & 7
        vals.append(m / 512.0 if e == 0 else (1 + m / 8.0) * 2.0 ** (e - 7))
    return torch.tensor(vals, dtype=torch.float32, device=device)


def global_reciprocal(torch, input_global_scale):
    """g = 1 / input_global_scale in F32 on the CPU (engine/nv4_ct.py: xg = 1.0 / igs.float())."""
    igs = torch.as_tensor(input_global_scale, dtype=torch.float32).reshape(()).cpu()
    if not bool(torch.isfinite(igs)) or float(igs) <= 0:
        raise ValueError("input_global_scale must be positive finite")
    return 1.0 / igs


class Nvfp4ActivationQuantizer:
    """Per-device helper; tables are created once."""

    def __init__(self, torch, device):
        self.torch = torch
        self.device = torch.device(device)
        self.e4m3 = e4m3_table(torch, self.device)
        self.e2m1 = torch.tensor(E2M1_VALUES, dtype=torch.float32, device=self.device)

    def quantize(self, x, g):
        """x [M, K] (any float dtype; BF16 in the model) and g (0-d F32) ->
        dict(codes u8 [M, K], scale_code u8 [M, K/16], unscaled F32 [M, K] = E2M1*s8 with sign,
             dequant F32 [M, K] = unscaled * g)."""
        torch = self.torch
        M, K = x.shape
        if K % 16:
            raise ValueError("K must be a multiple of 16")
        g = g.to(device=x.device, dtype=torch.float32).reshape(())
        v = x.float().reshape(M, K // 16, 16)
        bamax = v.abs().amax(-1)
        a = torch.clamp(bamax / (6.0 * g), max=448.0)
        t = self.e4m3
        up = torch.searchsorted(t, a.contiguous()).clamp(max=126)       # first table value >= a
        lo = (up - 1).clamp(min=0)
        dl, du = a - t[lo], t[up] - a
        pick_lo = (dl < du) | ((dl == du) & (lo % 2 == 0))               # nearest, ties to even mantissa
        sc = torch.where(pick_lo, lo, up)
        s8 = t[sc]
        sf = torch.clamp(s8 * g, min=1e-30)
        q = torch.clamp(v / sf[..., None], -6.0, 6.0)
        aq = q.abs()
        idx = ((aq > 0.25).to(torch.int32) + (aq >= 0.75).to(torch.int32) + (aq > 1.25).to(torch.int32)
               + (aq >= 1.75).to(torch.int32) + (aq > 2.5).to(torch.int32) + (aq >= 3.5).to(torch.int32)
               + (aq > 5.0).to(torch.int32))
        neg = q < 0
        mag = self.e2m1[idx]
        signed = torch.where(neg, -mag, mag)
        unscaled = signed * s8[..., None]
        return {"codes": (idx | (neg.to(torch.int32) << 3)).to(torch.uint8).reshape(M, K),
                "scale_code": sc.to(torch.uint8),
                "unscaled": unscaled.reshape(M, K),
                "dequant": (unscaled * g).reshape(M, K)}


def self_test(torch, device, goldens_path):
    """Replay the static goldens on `device`; returns a receipt dict, raises on any mismatch."""
    import numpy as np
    d = json.loads(Path(goldens_path).read_text())
    qz = Nvfp4ActivationQuantizer(torch, device)
    n_inputs = 0
    for c in d["cases"]:
        M, K = c["shape"]
        bits = np.array(c["input_bf16_bits"], dtype=np.uint16).astype(np.uint32) << 16
        x = torch.from_numpy(bits.view(np.float32).reshape(M, K).copy()).to(torch.bfloat16).to(device)
        igs = torch.from_numpy(np.array([c["input_global_scale_f32_bits"]], dtype=np.uint32).view(np.float32).copy())
        g = global_reciprocal(torch, igs)
        if int(np.array([float(g)], dtype=np.float32).view(np.uint32)[0]) != c["global_scale_f32_bits"]:
            raise AssertionError(f"{c['id']}: global reciprocal bits differ")
        r = qz.quantize(x, g)
        codes = r["codes"].cpu().numpy()
        packed = (codes[:, 0::2] | (codes[:, 1::2] << 4)).astype(np.uint8).reshape(-1)
        if packed.tolist() != c["packed_e2m1_u8"]:
            raise AssertionError(f"{c['id']}: packed E2M1 codes differ on {device}")
        if r["scale_code"].cpu().numpy().reshape(-1).tolist() != c["scale_logical_e4m3_u8"]:
            raise AssertionError(f"{c['id']}: E4M3 block scale bytes differ on {device}")
        deq = r["dequant"].cpu().numpy().astype(np.float32).view(np.uint32).reshape(-1)
        if deq.tolist() != c["dequant_f32_bits"]:
            raise AssertionError(f"{c['id']}: decoded F32 bits differ on {device}")
        n_inputs += M * K
    return {"status": "passed", "device": str(device), "cases": len(d["cases"]), "inputs": n_inputs,
            "goldens_sha256": __import__("hashlib").sha256(Path(goldens_path).read_bytes()).hexdigest(),
            "goldens_schema": d.get("schema"), "engine_revision": d.get("engine_revision")}


def compare_with_numpy_oracle(torch, seed=20261210, rows=512, cols=1024):
    """Randomized CPU comparison with tools/nvfp4_reference.quantize_activation_reference (decoded F32 bits)."""
    import sys
    import numpy as np
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import nvfp4_reference as ref
    rng = np.random.default_rng(seed)
    qz = Nvfp4ActivationQuantizer(torch, "cpu")
    checked = 0
    for igs, spread in ((169.0, 4.0), (0.59375, 300.0), (34.5, 1e-3), (3.390625, 1e4), (12.125, 50.0)):
        x = (rng.standard_normal((rows, cols)) * spread * rng.random((1, cols)) ** 3).astype(np.float32)
        x[0, :16] = 0.0
        x[1, :16] = -0.0
        x[2, :16] = 1e6                                             # forces the 448 block-scale clamp (saturation)
        xb = torch.from_numpy(x).to(torch.bfloat16)
        want = ref.quantize_activation_reference(xb.float().numpy(), igs)
        got = qz.quantize(xb, global_reciprocal(torch, igs))["dequant"].numpy()
        if not np.array_equal(want.view(np.uint32), got.astype(np.float32).view(np.uint32)):
            bad = int((want.view(np.uint32) != got.astype(np.float32).view(np.uint32)).sum())
            raise AssertionError(f"numpy oracle disagrees on {bad} values (igs {igs})")
        checked += x.size
    return {"status": "passed", "values": checked, "oracle": "tools/nvfp4_reference.py quantize_activation_reference"}


def main():
    import argparse
    import torch
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--goldens", type=Path, required=True)
    p.add_argument("--device", default="cpu")
    a = p.parse_args()
    out = {"self_test": self_test(torch, a.device, a.goldens)}
    if a.device == "cpu":
        out["numpy_oracle"] = compare_with_numpy_oracle(torch)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
