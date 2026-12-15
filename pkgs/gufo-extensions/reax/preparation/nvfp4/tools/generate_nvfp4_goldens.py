#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CPU packed-byte goldens for the released static-global NVFP4 quantizer.

Uses the author's Torch E2M1 code selection and scale swizzle unchanged.
The surrounding F32 static-g arithmetic follows fp4_triton._quant16 exactly.
No CUDA/Triton kernel is run. These are quantizer/decoder probes, not GEMMs.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import struct

import numpy as np
import torch


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def bits(x):return np.asarray(x,dtype="<f4").view("<u4").reshape(-1).astype(np.uint64).tolist()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("engine",type=Path);p.add_argument("output",type=Path);a=p.parse_args()
    source=a.engine/"engine/fp4.py"
    spec=importlib.util.spec_from_file_location("official_fp4",source)
    author=importlib.util.module_from_spec(spec);spec.loader.exec_module(author)
    rng=np.random.default_rng(20261210)
    cases=[]
    def add(name,x,igs=1):cases.append((name,np.asarray(x,dtype=np.float32),np.float32(igs)))
    zeros=np.zeros((4,32),dtype=np.float32);zeros[:,1::2]=-np.float32(0)
    add("signed-zeros",zeros)
    mids=[.25,.75,1.25,1.75,2.5,3.5,5]
    tie=np.array(mids+[-x for x in mids]+[6,-6],dtype=np.float32)
    add("all-e2m1-midpoints",np.tile(tie,(2,2)))
    scale_sub=[0,1/1024,3/1024,5/1024,7/1024,9/1024,11/1024,13/1024,15/1024,1/64]
    add("e4m3-subnormal-scale-ties",np.repeat(np.array(scale_sub,dtype=np.float32)*6,16).reshape(1,-1))
    scale_ties=[1.0625,1.1875,1.3125,1.4375,1.5625,1.6875,1.8125,1.9375,15.5,31,62,124,248,432,464,896]
    add("e4m3-normal-scale-ties-and-clamp",np.repeat(np.array(scale_ties,dtype=np.float32)*6,16).reshape(1,-1))
    huge=np.array([0x7f7f,0xff7f,0,0x8000]*16,dtype=np.uint16).astype(np.uint32)
    add("finite-bf16-max-saturation",(huge<<16).view(np.float32).reshape(2,32),1e8)
    add("nonzero-input-zero-scale",np.tile(np.array([1e-20,-1e-20,1e-12,-1e-12],dtype=np.float32),(2,8)))
    tiny=np.array([1,0x8001,2,0x8002,0x007f,0x807f,0x0080,0x8080],dtype=np.uint32)
    add("bf16-subnormal-inputs",np.tile((tiny<<16).view(np.float32),(2,4)),1e-8)
    add("non-power-of-two-global-reciprocal",rng.standard_normal((3,48),dtype=np.float32)*3,1.3)
    for rows,cols in [(1,16),(31,48),(32,64),(33,80),(127,16),(128,48),(129,80)]:
        add(f"swizzle-{rows}x{cols}",rng.standard_normal((rows,cols),dtype=np.float32),17)
    for i in range(17):
        rows=1+i%5;cols=[16,32,48,64,80,128][i%6]
        amplitude=np.float32(10.0**((i%9)-4));igs=[.001,1,1.3,17,100000][i%5]
        x=rng.standard_normal((rows,cols),dtype=np.float32)*amplitude
        x.reshape(-1)[::19]=0;x.reshape(-1)[1::29]=-np.float32(0)
        add(f"seeded-random-{i:02d}",x,igs)
    if len(cases)!=32:raise AssertionError(len(cases))
    out=[]
    for name,input_f32,igs_np in cases:
        x=torch.from_numpy(input_f32).to(torch.bfloat16)
        igs=torch.tensor(igs_np.item(),dtype=torch.float32)
        g=1.0/igs
        rows,cols=x.shape
        blk=x.float().reshape(rows,cols//16,16)
        local=(blk.abs().amax(-1)/(6.0*g)).clamp(max=448.0).to(torch.float8_e4m3fn)
        denom=(local.float()*g).clamp(min=1e-30)
        q=(blk/denom[...,None]).clamp(-6,6)
        code=author.f32_to_e2m1_codes(q).reshape(rows,cols)
        packed=(code[:,1::2]<<4)|code[:,::2]
        swizzled=author.to_blocked(local)
        values=author.E2M1[(code&7).long()]*torch.where(code>=8,-1.0,1.0)
        dequant=(values.reshape(rows,cols//16,16)*local.float()[...,None]).reshape(rows,cols)*g
        out.append({"id":name,"shape":[rows,cols],"input_bf16_bits":x.view(torch.int16).numpy().view(np.uint16).reshape(-1).astype(np.uint64).tolist(),"input_global_scale_f32_bits":bits(igs.numpy())[0],"global_scale_f32_bits":bits(g.numpy())[0],"packed_e2m1_u8":packed.numpy().reshape(-1).tolist(),"scale_logical_e4m3_u8":local.view(torch.uint8).numpy().reshape(-1).tolist(),"scale_swizzled_e4m3_u8":swizzled.view(torch.uint8).numpy().reshape(-1).tolist(),"scale_swizzled_bytes":swizzled.numel(),"dequant_f32_bits":bits(dequant.numpy())})
    result={"schema":"reax-nvfp4-static-goldens-v1","release_revision":"5fe7ccea482bc7d63c65296eae1df5763ce04564","engine_revision":"2cccfee650459a3f49fdf33cef1080ac12ac55f6","source_sha256":{"engine/fp4.py":sha(source),"engine/fp4_triton.py":sha(a.engine/"engine/fp4_triton.py")},"torch":torch.__version__,"numpy":np.__version__,"seed":20261210,"scope":"CPU quantizer bytes and standalone dequantization. No GEMM, fused norm/activation, GPU, or model inference.","cases":out}
    a.output.write_text(json.dumps(result,separators=(",",":"))+"\n")
    print(json.dumps({"path":str(a.output),"sha256":sha(a.output),"bytes":a.output.stat().st_size,"cases":len(out),"input_values":sum(len(c["input_bf16_bits"]) for c in out),"gpu_used":False}))


if __name__=="__main__":main()
