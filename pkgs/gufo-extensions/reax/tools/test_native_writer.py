#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check native lazy direct-write vs spool byte identity on a tiny GGUF."""
import argparse
import hashlib
from pathlib import Path
import sys
import tempfile

p=argparse.ArgumentParser(description=__doc__);p.add_argument("llama",type=Path);a=p.parse_args()
sys.path.insert(0,str(a.llama/"gguf-py"))
import gguf
import numpy as np

def write(path,spool):
    w=gguf.GGUFWriter(path=None,arch="gemma4",use_temp_file=spool)
    w.add_string("general.name","native writer equivalence")
    w.add_tensor("reax.readout.weight",np.arange(32,dtype=np.float32).reshape(2,16),raw_dtype=gguf.GGMLQuantizationType.F32)
    chunks=[lambda i=i:np.full((2,16),i+.25,dtype=np.float32) for i in range(3)]
    tensor=gguf.LazyChunkedTensor(chunks,(6,16),np.float32).quantize(gguf.GGMLQuantizationType.BF16)
    w.add_tensor("blk.0.attn_q.weight",tensor,raw_dtype=gguf.GGMLQuantizationType.BF16)
    w.write_header_to_file(path=path);w.write_kv_data_to_file();w.write_tensors_to_file();w.close()

with tempfile.TemporaryDirectory() as d:
    r=Path(d);write(r/"direct.gguf",False);write(r/"spool.gguf",True)
    x,y=(r/"direct.gguf").read_bytes(),(r/"spool.gguf").read_bytes()
    if x!=y:raise AssertionError("native writer modes changed artifact bytes")
    print({"status":"passed","bytes":len(x),"sha256":hashlib.sha256(x).hexdigest(),"gpu_used":False})
