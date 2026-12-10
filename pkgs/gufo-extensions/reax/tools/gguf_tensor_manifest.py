#!/usr/bin/env python3
"""Stream a GGUF file and write a per-tensor SHA-256 manifest (the loaders' oracle).

Reads only the header and tensor-info table into memory; tensor payloads are hashed in
bounded chunks with pread, so RSS stays far below 2 GiB regardless of file size.

Usage: gguf_tensor_manifest.py MODEL.gguf OUT.json [--threads N] [--file-sha256]
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor

MAGIC = b"GGUF"
CHUNK = 8 << 20
# ggml type id -> (name, elements per block, bytes per block)
TYPES = {
    0: ("F32", 1, 4), 1: ("F16", 1, 2), 2: ("Q4_0", 32, 18), 3: ("Q4_1", 32, 20),
    6: ("Q5_0", 32, 22), 7: ("Q5_1", 32, 24), 8: ("Q8_0", 32, 34), 9: ("Q8_1", 32, 36),
    10: ("Q2_K", 256, 84), 11: ("Q3_K", 256, 110), 12: ("Q4_K", 256, 144),
    13: ("Q5_K", 256, 176), 14: ("Q6_K", 256, 210), 15: ("Q8_K", 256, 292),
    24: ("I8", 1, 1), 25: ("I16", 1, 2), 26: ("I32", 1, 4), 27: ("I64", 1, 8),
    28: ("F64", 1, 8), 30: ("BF16", 1, 2),
}
SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?",
          10: "<Q", 11: "<q", 12: "<d"}


class Reader:
    def __init__(self, f):
        self.f = f

    def take(self, n):
        b = self.f.read(n)
        if len(b) != n:
            raise ValueError("truncated GGUF header")
        return b

    def unpack(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self):
        return self.take(self.unpack("<Q")).decode("utf-8", "replace")

    def value(self, vt):
        if vt in SCALAR:
            return self.unpack(SCALAR[vt])
        if vt == 8:
            return self.string()
        if vt == 9:
            et = self.unpack("<I")
            n = self.unpack("<Q")
            if et in SCALAR:  # skip fixed-size arrays in one read
                self.take(n * struct.calcsize(SCALAR[et]))
                return None
            for _ in range(n):
                self.value(et)
            return None
        raise ValueError(f"unknown GGUF value type {vt}")


def parse_header(path):
    with open(path, "rb", buffering=1 << 20) as f:
        r = Reader(f)
        if r.take(4) != MAGIC:
            raise ValueError("not a GGUF file")
        version = r.unpack("<I")
        n_tensors = r.unpack("<Q")
        n_kv = r.unpack("<Q")
        alignment = 32
        for _ in range(n_kv):
            key = r.string()
            v = r.value(r.unpack("<I"))
            if key == "general.alignment":
                alignment = int(v)
        infos = []
        for _ in range(n_tensors):
            name = r.string()
            nd = r.unpack("<I")
            dims = [r.unpack("<Q") for _ in range(nd)]
            ttype = r.unpack("<I")
            off = r.unpack("<Q")
            infos.append((name, dims, ttype, off))
        pos = f.tell()
    data_start = (pos + alignment - 1) // alignment * alignment
    return version, alignment, data_start, infos


def tensor_bytes(dims, ttype):
    if ttype not in TYPES:
        return None
    _, blk, size = TYPES[ttype]
    n = 1
    for d in dims:
        n *= d
    if n % blk:
        raise ValueError(f"element count {n} not a multiple of block {blk}")
    return n // blk * size


def hash_range(fd, start, length):
    h = hashlib.sha256()
    done = 0
    while done < length:
        b = os.pread(fd, min(CHUNK, length - done), start + done)
        if not b:
            raise ValueError("short read")
        h.update(b)
        done += len(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("out")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--file-sha256", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    size = os.path.getsize(a.model)
    version, alignment, data_start, infos = parse_header(a.model)
    order = sorted(range(len(infos)), key=lambda i: infos[i][3])
    # byte length: from type when known; else from the gap to the next tensor.
    lengths = {}
    for k, i in enumerate(order):
        name, dims, ttype, off = infos[i]
        nxt = infos[order[k + 1]][3] if k + 1 < len(order) else size - data_start
        calc = tensor_bytes(dims, ttype)
        gap = nxt - off
        if calc is None:
            calc = gap
        if calc > gap:
            raise ValueError(f"tensor {name} overruns: {calc} > {gap}")
        lengths[i] = calc
    fd = os.open(a.model, os.O_RDONLY)
    try:
        with ThreadPoolExecutor(a.threads) as ex:
            futs = {i: ex.submit(hash_range, fd, data_start + infos[i][3], lengths[i])
                    for i in range(len(infos))}
            hashes = {i: f.result() for i, f in futs.items()}
    finally:
        os.close(fd)
    tensors = []
    for i, (name, dims, ttype, off) in enumerate(infos):
        tensors.append({
            "name": name,
            "type": TYPES.get(ttype, (f"type{ttype}",))[0],
            "type_id": ttype,
            "shape": dims,  # GGUF order: innermost (ne0) first
            "offset": off,
            "bytes": lengths[i],
            "sha256": hashes[i],
        })
    doc = {
        "schema": "reax-gguf-tensor-sha256/1",
        "file": os.path.basename(a.model),
        "file_bytes": size,
        "gguf_version": version,
        "alignment": alignment,
        "data_start": data_start,
        "tensor_count": len(infos),
        "tensor_bytes_total": sum(lengths.values()),
        "seconds": round(time.time() - t0, 1),
        "tensors": tensors,
    }
    if a.file_sha256:
        h = hashlib.sha256()
        with open(a.model, "rb") as f:
            while True:
                b = f.read(CHUNK)
                if not b:
                    break
                h.update(b)
        doc["file_sha256"] = h.hexdigest()
    with open(a.out, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    print(f"{a.model}: {len(infos)} tensors, {doc['seconds']}s", file=sys.stderr)


if __name__ == "__main__":
    main()
