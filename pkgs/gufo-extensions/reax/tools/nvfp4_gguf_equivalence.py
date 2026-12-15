#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Full-tensor equivalence: released Karpo NVFP4 checkpoint vs the native W4A16 GGUF.

Every NVFP4 projection of part-karpo is decoded with the UPSTREAM code itself
(reaxlabs/reax-engine@2cccfee6 engine/nv4_ct.py CtCheckpoint + Nvfp4Linear.dequant,
which uses engine/fp4.py's E2M1 table and to_blocked swizzle), rounded once to
BF16 (round-to-nearest-even, torch), and compared bit for bit with the GGUF's
BF16 tensor. Every F32 GGUF tensor is compared with its source (BF16 norms and
layer scalars widen exactly; the readout is F32), the token embedding bit for
bit, and the generated rope_freqs with the converter's documented formula.

CPU only, streaming: one row chunk of one tensor is resident at a time and the
page cache of every byte range already read is dropped (posix_fadvise
DONTNEED), so the run does not evict other jobs' cached model files.
Run on compute through tools/compute_python.py (GPUs hidden). No GPU use.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sys
import time

PREFIX = "model.language_model."
SUFFIXES = ("weight_packed", "weight_scale", "weight_global_scale", "input_global_scale")


def sha(path):
    """SHA256, dropping the page cache behind the read (a 61 GB file must not evict other jobs' cached models)."""
    h = hashlib.sha256()
    done = 0
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
            try:
                os.posix_fadvise(f.fileno(), done, len(b), os.POSIX_FADV_DONTNEED)
            except OSError:
                pass
            done += len(b)
    return h.hexdigest()


def drop_cache(path, offset, length):
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, offset, length, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
    except OSError:
        pass


class GgufTensors:
    """Raw little-endian views of a GGUF file's tensors through the pinned converter's own reader."""

    def __init__(self, path, gguf):
        self.path = str(path)
        self.reader = gguf.GGUFReader(self.path)
        self.t = {t.name: t for t in self.reader.tensors}

    def array(self, name, np):
        t = self.t[name]
        shape = tuple(int(x) for x in reversed(t.shape.tolist()))
        dtype = {"BF16": "<u2", "F32": "<f4"}[t.tensor_type.name]
        return np.memmap(self.path, mode="r", dtype=dtype, offset=int(t.data_offset), shape=shape), t

    def drop(self, name):
        t = self.t[name]
        drop_cache(self.path, int(t.data_offset), int(t.n_bytes))


def source_range(ckpt, name):
    """(file, absolute byte offset, length) of a safetensors tensor, for cache dropping only."""
    import struct
    fn = ckpt.root / ckpt.where[name]
    with open(fn, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        hdr = json.loads(f.read(n))
    a, b = hdr[name]["data_offsets"]
    return str(fn), 8 + n + a, b - a


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--release", type=Path, required=True, help="reax-1.4-release root (part-karpo, engine/)")
    p.add_argument("--gguf", type=Path, required=True)
    p.add_argument("--llama-source", type=Path, required=True, help="pinned llama.cpp converter checkout (gguf-py)")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--chunk-rows", type=int, default=1024, help="multiple of 128 (the swizzled scale tile)")
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--limit-projections", type=int, default=0, help="dry run: stop after N projections (0 = all)")
    p.add_argument("--skip-hash", action="store_true", help="do not hash the 61 GB GGUF (dry runs)")
    a = p.parse_args()
    if a.chunk_rows % 128 or a.chunk_rows <= 0:
        p.error("--chunk-rows must be a positive multiple of 128")
    if not 1 <= a.threads <= 8:
        p.error("--threads must be 1..8")
    for k in ("HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES"):
        if os.environ.get(k, None) != "":
            p.error(f"{k} must be set and empty (GPU hidden): run through tools/compute_python.py")
    part = a.release / "part-karpo"
    sys.path[:0] = [str(a.release / "engine"), str(a.llama_source / "gguf-py")]
    import numpy as np
    import torch
    torch.set_num_threads(a.threads)
    import gguf
    from engine import nv4_ct, fp4  # the released modules, imported unchanged
    t0 = time.time()
    upstream = {rel: sha(a.release / "engine" / rel) for rel in ("engine/nv4_ct.py", "engine/fp4.py", "engine/fp4_triton.py")}
    ckpt = nv4_ct.CtCheckpoint(part)               # validates the W4A4 scheme exactly as the release does
    if ckpt.prefix != PREFIX:
        raise SystemExit(f"unexpected upstream prefix {ckpt.prefix!r}")
    g = GgufTensors(a.gguf, gguf)
    cfg = json.loads((part / "config.json").read_text())["text_config"]
    nlayers = int(cfg["num_hidden_layers"])
    tmap = gguf.get_tensor_name_map(gguf.MODEL_ARCH.GEMMA4, nlayers)

    def gguf_name(src):
        """The converter's own HF->GGUF mapping (convert_gemma_gufo filtered name, Gemma4Model.filter_tensors)."""
        hf = "model." + src[len(PREFIX):]
        if hf.endswith("layer_scalar"):
            hf += ".weight"
        name = tmap.get_name(hf, try_suffixes=(".weight", ".bias"))   # returns the mapped name WITH the suffix
        if name is None or not name.endswith(".weight"):
            raise SystemExit(f"no GGUF mapping for {src}: {name}")
        return name

    text = sorted(n for n in ckpt.where if n.startswith(PREFIX))
    projections = sorted({n[: -len("weight_packed")] for n in text if n.endswith(".weight_packed")})
    quant_names = {b + s for b in projections for s in SUFFIXES}
    plain = [n for n in text if n not in quant_names]
    seen_gguf = set()
    records = {"projections": [], "plain": []}
    mism_total = 0
    values_total = 0
    for i, base in enumerate(projections):
        if a.limit_projections and i >= a.limit_projections:
            break
        name = gguf_name(base + "weight")
        arr, info = g.array(name, np)
        if info.tensor_type.name != "BF16":
            raise SystemExit(f"{name}: GGUF type {info.tensor_type.name}, expected BF16")
        packed = ckpt.get(base + "weight_packed")
        scale = ckpt.get(base + "weight_scale")
        wgs = ckpt.get(base + "weight_global_scale")
        igs = ckpt.get(base + "input_global_scale")
        n, k2 = packed.shape
        if arr.shape != (n, 2 * k2):
            raise SystemExit(f"{name}: shape {arr.shape} vs source {(n, 2 * k2)}")
        mism = 0
        max_ulp = 0
        first = None
        digest = hashlib.sha256()     # of the upstream BF16 bytes, row-major: the GPU loader's per-tensor check value
        for r0 in range(0, n, a.chunk_rows):
            r1 = min(n, r0 + a.chunk_rows)
            lin = nv4_ct.Nvfp4Linear(packed[r0:r1], scale[r0:r1], wgs, igs, "cpu")   # upstream module, CPU device
            dec = lin.dequant()                                                       # float32 [rows, K]
            if not torch.isfinite(dec).all():
                raise SystemExit(f"{base}: nonfinite decoded weight")
            bits = dec.to(torch.bfloat16).view(torch.int16).numpy().view("<u2")
            digest.update(np.ascontiguousarray(bits).tobytes())
            ref = np.asarray(arr[r0:r1])
            neq = bits != ref
            c = int(neq.sum())
            if c:
                mism += c
                d = np.abs(bits.astype(np.int32)[neq] - ref.astype(np.int32)[neq])
                max_ulp = max(max_ulp, int(d.max()))
                if first is None:
                    rr, cc = np.argwhere(neq)[0]
                    first = {"row": int(r0 + rr), "col": int(cc), "upstream_bf16": int(bits[rr, cc]), "gguf_bf16": int(ref[rr, cc])}
            del lin, dec, bits, ref, neq
        g.drop(name)
        for s in SUFFIXES:
            drop_cache(*source_range(ckpt, base + s))
        mism_total += mism
        values_total += n * 2 * k2
        seen_gguf.add(name)
        rec = {"source": base + "weight_packed", "gguf": name, "shape": [n, 2 * k2], "mismatches": mism,
               "bf16_sha256": digest.hexdigest(),
               "weight_global_scale": float(wgs.float().reshape(())), "input_global_scale": float(igs.float().reshape(()))}
        if mism:
            rec.update(max_bf16_ulp=max_ulp, first_mismatch=first)
        records["projections"].append(rec)
        print(json.dumps({"i": i, "gguf": name, "mismatches": mism, "elapsed_s": round(time.time() - t0, 1)}), flush=True)
    full = not a.limit_projections
    # plain (non-projection) text tensors: embeddings BF16 bit for bit, norms/scalars widened to F32
    plain_mism = 0
    from safetensors import safe_open
    if True:
        for src in plain:
            name = gguf_name(src)
            arr, info = g.array(name, np)
            if info.tensor_type.name == "BF16":
                with safe_open(str(ckpt.root / ckpt.where[src]), framework="pt", device="cpu") as f:
                    sl = f.get_slice(src)
                    sshape = tuple(sl.get_shape())
                    if sl.get_dtype() != "BF16":
                        raise SystemExit(f"{src}: source {sl.get_dtype()} vs GGUF BF16")
                    rows = arr.shape[0]
                    if sshape[1:] != arr.shape[1:] or rows > sshape[0]:
                        raise SystemExit(f"{src}: shape {sshape} vs GGUF {arr.shape}")
                    c = 0
                    for r0 in range(0, rows, 8192):       # row chunks: the 2.8 GB table is never resident twice
                        r1 = min(rows, r0 + 8192)
                        s = sl[r0:r1].view(torch.int16).numpy().view("<u2")
                        c += int((s != np.asarray(arr[r0:r1])).sum())
                extra = {"source_rows": int(sshape[0]), "gguf_rows": int(rows)}
            else:
                t = ckpt.get(src)
                sf = t.float().reshape(arr.shape).numpy()
                c = int((sf.view("<u4") != np.asarray(arr).view("<u4")).sum())
                extra = {"source_dtype": str(t.dtype).replace("torch.", "")}
            g.drop(name)
            drop_cache(*source_range(ckpt, src))
            plain_mism += c
            seen_gguf.add(name)
            records["plain"].append({"source": src, "gguf": name, "gguf_type": info.tensor_type.name,
                                     "shape": list(arr.shape), "mismatches": c, **extra})
    # readout: F32 bit for bit with readout.safetensors
    from safetensors.torch import load_file
    ro = load_file(str(part / "readout.safetensors"))["weight"]
    arr, info = g.array("reax.readout.weight", np)
    ro_mism = int((ro.numpy().view("<u4") != np.asarray(arr).view("<u4")).sum()) if tuple(ro.shape) == arr.shape else -1
    seen_gguf.add("reax.readout.weight")
    # rope_freqs: generated by Gemma4Model.generate_extra_tensors from the config
    rp = cfg["rope_parameters"]["full_attention"]
    hd_full = next(int(v["head_dim"]) for k, v in cfg["per_layer_config"].items() if cfg["layer_types"][int(k)] == "full_attention")
    n_rot = int(hd_full * rp["partial_rotary_factor"] / 2)
    expected = np.array([1.0] * n_rot + [1e30] * (hd_full // 2 - n_rot), dtype=np.float32)
    arr, info = g.array("rope_freqs.weight", np)
    rope_mism = int((expected.view("<u4") != np.asarray(arr).view("<u4")).sum()) if expected.shape == arr.shape else -1
    seen_gguf.add("rope_freqs.weight")
    unmatched = sorted(set(g.t) - seen_gguf) if full else []
    types = {}
    for t in g.reader.tensors:
        types[t.tensor_type.name] = types.get(t.tensor_type.name, 0) + 1
    f32_checked = sum(r["gguf_type"] == "F32" for r in records["plain"]) + 2
    ok = full and mism_total == 0 and plain_mism == 0 and ro_mism == 0 and rope_mism == 0 and not unmatched \
        and len(records["projections"]) == len(projections)
    import transformers
    out = {
        "schema": "reax-karpo-converter-equivalence-v1",
        "status": ("passed" if ok else "FAILED") if full else "dry-run",
        "gpu_used": False,
        "method": "upstream engine/nv4_ct.py CtCheckpoint + Nvfp4Linear.dequant (CPU, row chunks of %d) -> torch BF16 RNE, "
                  "compared bit for bit with the GGUF BF16 bytes; F32/embedding tensors compared bit for bit" % a.chunk_rows,
        "release": str(a.release), "gguf": str(a.gguf),
        "gguf_sha256": None if a.skip_hash else sha(a.gguf),
        "gguf_tensor_types": types, "gguf_tensor_count": len(g.t),
        "upstream_sha256": upstream,
        "source_index_sha256": sha(part / "model.safetensors.index.json"),
        "source_config_sha256": sha(part / "config.json"),
        "projections_total": len(projections), "projections_compared": len(records["projections"]),
        "projection_values_compared": values_total, "projection_mismatches": mism_total,
        "plain_tensors_compared": len(records["plain"]), "plain_mismatches": plain_mism,
        "f32_tensors_compared": f32_checked if full else None,
        "readout_mismatches": ro_mism, "rope_freqs_mismatches": rope_mism, "rope_freqs_n_rot": n_rot,
        "gguf_tensors_unmatched": unmatched,
        "environment": {"python": platform.python_version(), "torch": torch.__version__, "numpy": np.__version__,
                        "transformers": transformers.__version__, "threads": a.threads, "host": platform.node()},
        "elapsed_s": round(time.time() - t0, 1),
        "tensors": records,
    }
    a.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.output.with_suffix(a.output.suffix + ".tmp")
    tmp.write_text(json.dumps(out, indent=1) + "\n")
    tmp.replace(a.output)
    print(json.dumps({k: out[k] for k in ("status", "projections_compared", "projection_mismatches", "plain_tensors_compared",
                                          "plain_mismatches", "readout_mismatches", "rope_freqs_mismatches",
                                          "gguf_tensors_unmatched", "elapsed_s")}))
    return 0 if (ok or not full) else 1


if __name__ == "__main__":
    sys.exit(main())
