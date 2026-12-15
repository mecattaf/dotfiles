#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CPU-only numerical probe against the pinned author's Torch FP4 reference."""
import argparse
import importlib.util
import json
from pathlib import Path
import numpy as np
import torch
from nvfp4_reference import dequantize,quantize_activation_reference

p=argparse.ArgumentParser(description=__doc__);p.add_argument("engine",type=Path);a=p.parse_args()
spec=importlib.util.spec_from_file_location("author_fp4",a.engine/"engine/fp4.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
rng=np.random.default_rng(20261210)
rows=[]
for igs in [.001,1,1.3,17,100000]:
    x=torch.from_numpy(rng.standard_normal((8,128),dtype=np.float32)*3).to(torch.bfloat16)
    # Author's quantize_nvfp4 obtains g from amax/(448*6), while production
    # Nvfp4Linear stores the calibrated reciprocal. Construct amax in F32.
    ig=torch.tensor([igs],dtype=torch.float32)
    g=(1/ig).reshape(())
    pk,blocked,_=m.quantize_nvfp4(x,global_amax=g*(448*6))
    # Inverse of the author's to_blocked swizzle, preserving raw scale bytes.
    rb,cb=1,2
    flat=blocked.view(torch.uint8)
    t=flat.reshape(-1,32,16).reshape(-1,32,4,4).transpose(1,2).reshape(rb,cb,128,4).permute(0,2,1,3)
    scale=t.reshape(rb*128,cb*4)[:8,:8].numpy()
    expected=dequantize(pk.view(torch.uint8).numpy(),scale,float(ig))
    actual=quantize_activation_reference(x.float().numpy(),float(ig))
    diff=np.max(np.abs(expected-actual))
    if not np.array_equal(expected,actual):raise AssertionError((igs,float(diff)))
    rows.append({"input_global_scale":igs,"max_abs_difference":float(diff),"values":actual.size})
print(json.dumps({"status":"passed","gpu_used":False,"torch":torch.__version__,"probes":rows},indent=2))
