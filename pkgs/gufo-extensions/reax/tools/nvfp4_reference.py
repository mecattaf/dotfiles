#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CPU oracle and bounded offline export for REAX 1.4's published Karpo NVFP4.

Layout derived from reaxlabs/reax-engine@2cccfee650459a3f49fdf33cef1080ac12ac55f6
engine/nv4_ct.py (MIT). No CUDA, Torch or model execution. NumPy is required.
The export is W4A16: it preserves quantized weights, NOT the reference's W4A4
activation rounding. Keep input_global_scale for a later W4A4 implementation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct

import numpy as np

E2M1 = np.array([0, .5, 1, 1.5, 2, 3, 4, 6], dtype=np.float32)
BYTE_SIZES = {"BOOL": 1, "U8": 1, "I8": 1, "F8_E4M3": 1, "F8_E5M2": 1,
              "I16": 2, "U16": 2, "F16": 2, "BF16": 2, "I32": 4, "U32": 4,
              "F32": 4, "I64": 8, "U64": 8, "F64": 8}
PROJECTION_SUFFIXES = ("weight_packed", "weight_scale", "weight_global_scale", "input_global_scale")


def e4m3fn(raw):
    """Decode the checkpoint's row-major F8_E4M3 scale bytes, including subnormals."""
    b = np.asarray(raw, dtype=np.uint8)
    e, m = ((b >> 3) & 15).astype(np.int32), (b & 7).astype(np.int32)
    normal = np.ldexp(1 + m.astype(np.float32) / 8, e - 7)
    v = np.where(e == 0, m.astype(np.float32) / 512, normal)
    v = np.where((e == 15) & (m == 7), np.nan, v)
    return np.where((b & 128) != 0, -v, v).astype(np.float32)


def dequantize(packed, scales, weight_global_scale):
    """U8[N,K/2], F8[N,K/16], reciprocal F32 scalar -> F32[N,K]."""
    pk = np.asarray(packed, dtype=np.uint8)
    sc = np.asarray(scales, dtype=np.uint8)
    if pk.ndim != 2 or pk.shape[1] % 8 or sc.shape != (pk.shape[0], pk.shape[1] // 8):
        raise ValueError(f"NVFP4 shape mismatch packed={pk.shape} scales={sc.shape}")
    g = float(weight_global_scale)
    if not math.isfinite(g) or g <= 0:
        raise ValueError("weight_global_scale must be positive finite")
    s = e4m3fn(sc)
    if not np.all(np.isfinite(s)) or np.any(s < 0):
        raise ValueError("weight scales must be nonnegative finite E4M3FN")
    codes = np.empty((pk.shape[0], pk.shape[1] * 2), dtype=np.uint8)
    codes[:, 0::2], codes[:, 1::2] = pk & 15, pk >> 4
    val = E2M1[codes & 7] * np.where((codes & 8) != 0, np.float32(-1), np.float32(1))
    # Match the author's operation order: compute the F32 reciprocal once,
    # then multiply. Dividing every product can differ by one F32 ULP.
    inverse = np.float32(1) / np.float32(g)
    return (val.reshape(pk.shape[0], -1, 16) * s[..., None]).reshape(val.shape) * inverse


def bf16_bits(values):
    """IEEE round-to-nearest-even F32 -> BF16 bits; finite weights only."""
    x = np.asarray(values, dtype="<f4")
    if not np.all(np.isfinite(x)):
        raise ValueError("nonfinite dequantized weight")
    b = x.view("<u4")
    return ((b + np.uint32(0x7fff) + ((b >> 16) & 1)) >> 16).astype("<u2")


def quantize_activation_reference(values, input_global_scale):
    """W4A4 activation rounding oracle: per16 E4M3 scales, E2M1 ties-to-even.

    Inputs are rounded to BF16, as required by the donor's public quantizer.
    Returns dequantized F32 activations. It does NOT run the Blackwell MMA,
    fused residual/norm/activation kernels, or reproduce their rounding.
    Formula matches engine/fp4_triton.nvfp4_quant_static: g=1/input_global_scale,
    scale=E4M3(amax(block)/(6*g)), code=RNE(x/(scale*g)).
    """
    x = np.asarray(values, dtype=np.float32)
    igs = float(input_global_scale)
    if x.ndim != 2 or x.shape[1] % 16 or not np.all(np.isfinite(x)):
        raise ValueError("activation shape must be finite [N,K], K multiple of16")
    if not math.isfinite(igs) or igs <= 0:
        raise ValueError("input_global_scale must be positive finite")
    x=(bf16_bits(x).astype("<u4") << 16).view("<f4")
    blocks = x.reshape(x.shape[0], -1, 16)
    g = np.float32(1) / np.float32(igs)
    a = np.minimum(np.max(np.abs(blocks), axis=-1) / (6 * g), 448)
    # Binary search exact E4M3 values; ties choose even trailing mantissa bit.
    vals = e4m3fn(np.arange(127, dtype=np.uint8))
    upper = np.searchsorted(vals, a).clip(0, 126)
    lower = np.maximum(0, upper - 1)
    dl, du = a - vals[lower], vals[upper] - a
    pick_lower = (dl < du) | ((dl == du) & ((lower & 1) == 0))
    scale = vals[np.where(pick_lower, lower, upper)]
    denom = np.maximum(scale * g, np.float32(1e-30))
    normalized = np.clip(np.abs(blocks) / denom[..., None], 0, 6)
    upper = np.searchsorted(E2M1, normalized).clip(0, 7)
    lower = np.maximum(0, upper - 1)
    dl, du = normalized - E2M1[lower], E2M1[upper] - normalized
    pick_lower = (dl < du) | ((dl == du) & ((lower & 1) == 0))
    codes = np.where(pick_lower, lower, upper)
    # Donor uses q<0, so negative zero receives the positive-zero code.
    out = (E2M1[codes] * np.where(blocks < 0, np.float32(-1), np.float32(1)) * scale[..., None]) * g
    return out.reshape(x.shape).astype(np.float32)


class Shard:
    def __init__(self, path):
        self.path = Path(path)
        with self.path.open("rb") as f:
            raw = f.read(8)
            if len(raw) != 8:
                raise ValueError(f"truncated safetensors header: {path}")
            n = struct.unpack("<Q", raw)[0]
            if not 2 <= n <= 16 * 1024 * 1024:
                raise ValueError(f"invalid safetensors header size: {n}")
            self.header = json.loads(f.read(n))
            self.start = n + 8
        size = self.path.stat().st_size - self.start
        spans = []
        for name, t in self.header.items():
            if name == "__metadata__":
                continue
            a, b = t["data_offsets"]
            if t["dtype"] not in BYTE_SIZES or any(not isinstance(d,int) or d < 0 for d in t["shape"]):
                raise ValueError(f"unsupported dtype/shape: {name}")
            if not 0 <= a <= b <= size or b-a != math.prod(t["shape"]) * BYTE_SIZES[t["dtype"]]:
                raise ValueError(f"tensor size mismatch: {name}")
            spans.append((a,b,name))
        spans.sort()
        if spans and (spans[0][0] != 0 or spans[-1][1] != size or any(a[1] != b[0] for a,b in zip(spans,spans[1:]))):
            raise ValueError(f"safetensors has holes/overlaps: {path}")

    def view(self, name):
        t = self.header[name]
        dtype = {"F32":"<f4", "U8":"u1", "F8_E4M3":"u1"}.get(t["dtype"])
        if dtype is None:
            raise ValueError(f"unsupported numeric view {t['dtype']}: {name}")
        return np.memmap(self.path, mode="r", offset=self.start+t["data_offsets"][0], dtype=dtype, shape=tuple(t["shape"]))


def preflight(root):
    root = Path(root)
    cfg = json.loads((root / "config.json").read_text())
    q = cfg.get("quantization_config") or {}
    if q.get("format") != "nvfp4-pack-quantized" or q.get("quant_method") not in (None,"compressed-tensors"):
        raise ValueError("checkpoint is not nvfp4-pack-quantized")
    groups=q.get("config_groups") or {}
    if not groups:raise ValueError("NVFP4 configuration needs a quantization group")
    for group in groups.values():
        w,a=group.get("weights") or {},group.get("input_activations") or {}
        if (w.get("num_bits"),w.get("group_size"),w.get("type"),a.get("num_bits"),a.get("group_size"),a.get("dynamic"))!=(4,16,"float",4,16,"local"):
            raise ValueError("unexpected NVFP4 W4A4 group configuration")
    index = json.loads((root / "model.safetensors.index.json").read_text())
    shards = {name: Shard(root / name) for name in sorted(set(index["weight_map"].values()))}
    tensors = {k:(shards[v],shards[v].header[k]) for k,v in index["weight_map"].items()}
    projected = []
    for k,(sh,t) in tensors.items():
        if not k.endswith(".weight_packed"):
            continue
        base = k[:-len("weight_packed")]
        expected = [base+s for s in PROJECTION_SUFFIXES]
        if any(name not in tensors for name in expected):
            raise ValueError(f"missing NVFP4 companion for {k}")
        if t["dtype"] != "U8" or len(t["shape"]) != 2 or t["shape"][1] % 8:
            raise ValueError(f"invalid packed tensor {k}")
        n,k2 = t["shape"]
        sc = tensors[base+"weight_scale"][1]
        if sc["dtype"] != "F8_E4M3" or sc["shape"] != [n,k2//8]:
            raise ValueError(f"invalid scale tensor {base}")
        for name in (base+"weight_global_scale",base+"input_global_scale"):
            f,tg = tensors[name]
            if tg["dtype"] != "F32" or tg["shape"] != [1] or not math.isfinite(float(f.view(name)[0])) or float(f.view(name)[0]) <= 0:
                raise ValueError(f"invalid global scale {name}")
        projected.append(base)
    if not projected:
        raise ValueError("checkpoint contains no NVFP4 projections")
    return cfg,index,shards,tensors,projected


def export(root, destination, chunk_rows=64):
    if not isinstance(chunk_rows,int) or isinstance(chunk_rows,bool) or chunk_rows<1:
        raise ValueError("chunk_rows must be a positive integer")
    cfg,index,shards,tensors,projected = preflight(root)
    dst = Path(destination)
    if dst.exists():
        raise FileExistsError("export destination must not exist")
    dst.mkdir(parents=True)
    quantized_names = {b+s for b in projected for s in PROJECTION_SUFFIXES}
    output_map, activation_scales, source_headers = {}, {}, {}
    for fn,sh in shards.items():
        entries = []
        for name,t in sh.header.items():
            if name == "__metadata__" or name in quantized_names:
                continue
            entries.append((name, t["dtype"], t["shape"], (sh,name)))
        for base in projected:
            if index["weight_map"][base+"weight_packed"] != fn:
                continue
            n,k2 = tensors[base+"weight_packed"][1]["shape"]
            entries.append((base+"weight", "BF16", [n,k2*2], base))
            s,_ = tensors[base+"input_global_scale"]
            activation_scales[base+"input_global_scale"] = float(s.view(base+"input_global_scale")[0])
        header,offset = {},0
        for name,dtype,shape,_ in entries:
            count = math.prod(shape)*BYTE_SIZES[dtype]
            header[name] = {"dtype":dtype,"shape":shape,"data_offsets":[offset,offset+count]}
            offset += count
            output_map[name]=fn
        header["__metadata__"]={"format":"pt","precision":"NVFP4-dequantized-BF16-W4A16","source":"decisionmodels/REAX-1.4@5fe7ccea482bc7d63c65296eae1df5763ce04564"}
        raw=json.dumps(header,separators=(",",":")).encode()
        raw += b" " * ((-len(raw))%8)
        outpath=dst/fn
        with outpath.open("xb") as out:
            out.write(struct.pack("<Q",len(raw)));out.write(raw)
            for name,dtype,shape,source in entries:
                if isinstance(source,tuple):
                    s,k=source;t=s.header[k];left=t["data_offsets"][1]-t["data_offsets"][0]
                    with s.path.open("rb") as inp:
                        inp.seek(s.start+t["data_offsets"][0])
                        while left:
                            buf=inp.read(min(left,8*1024*1024))
                            if not buf:raise ValueError("truncated source during copy")
                            out.write(buf);left-=len(buf)
                else:
                    base=source
                    def view(suffix):
                        name=base+suffix;s,_=tensors[name];return s.view(name)
                    pk,sc=view("weight_packed"),view("weight_scale")
                    wg=float(view("weight_global_scale")[0])
                    for row in range(0,shape[0],chunk_rows):
                        out.write(bf16_bits(dequantize(pk[row:row+chunk_rows],sc[row:row+chunk_rows],wg)).tobytes())
        source_headers[fn]=hashlib.sha256(json.dumps(sh.header,sort_keys=True).encode()).hexdigest()
    output_shards=[Shard(dst/fn) for fn in shards]
    total=sum(s.path.stat().st_size-s.start for s in output_shards)
    (dst/"model.safetensors.index.json").write_text(json.dumps({"metadata":{"total_size":total},"weight_map":output_map},indent=2)+"\n")
    cfg.pop("quantization_config",None);cfg["dtype"]="bfloat16"
    (dst/"config.json").write_text(json.dumps(cfg,indent=2)+"\n")
    for name in ("tokenizer.json","tokenizer_config.json","chat_template.jinja","decision_config.json","readout.safetensors","LICENSE","NOTICE"):
        source=Path(root)/name
        if source.exists():shutil.copyfile(source,dst/name)
    (dst/"NVFP4-DEQUANTIZED.json").write_text(json.dumps({"precision":"NVFP4-dequantized-BF16-W4A16","warning":"Does not reproduce the released W4A4 activation arithmetic. Not original BF16 Karpo.","source_headers_sha256":source_headers,"input_global_scales":activation_scales},indent=2)+"\n")
    return {"directory":str(dst),"projection_count":len(projected),"tensor_bytes":total}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path);p.add_argument("--output",type=Path);p.add_argument("--chunk-rows",type=int,default=64)
    a=p.parse_args()
    if a.chunk_rows<1: p.error("chunk-rows must be positive")
    if a.output:result=export(a.root,a.output,a.chunk_rows)
    else:
        _,_,_,tensors,projections=preflight(a.root)
        result={"status":"header-preflight-passed","projection_count":len(projections),"tensor_count":len(tensors),"precision":"published-NVFP4-W4A4","gpu_used":False}
    print(json.dumps(result,indent=2))


if __name__=="__main__":main()
