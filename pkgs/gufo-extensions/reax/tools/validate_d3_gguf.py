#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CPU artifact inspection and sampled tensor-boundary checks, not inference."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import numpy as np
from nvfp4_reference import Shard

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("root",type=Path);p.add_argument("gguf",type=Path);p.add_argument("--gufo-parser",type=Path,required=True)
a=p.parse_args()
spec=importlib.util.spec_from_file_location("gufo_gguf",a.gufo_parser);g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
state=g.parse_gguf(a.gguf);ts={t["name"]:t for t in state["tensors"]};meta=state["user_kv"]
expected_meta={"reax.checkpoint":"d3-ultra","reax.attention":"prefix_bidir","reax.layer_executions":64,"qwen35.block_count":64,"qwen35.embedding_length":5120,"qwen35.feed_forward_length":17408,"qwen35.attention.head_count":24,"qwen35.full_attention_interval":4,"qwen35.rope.freq_base":10000000.0,"qwen35.rope.dimension_count":64}
for k,v in expected_meta.items():
 if meta.get(k)!=v:raise AssertionError((k,meta.get(k),v))
if any("qkv_gate" in n or "beta_alpha" in n for n in ts):raise AssertionError("unexpected fused tensor")
if "output.weight" in ts:raise AssertionError("full LMhead should not be exported")
if ts["reax.readout.weight"]["shape"]!=[255,5120] or ts["reax.readout.weight"]["type_name"]!="F32":raise AssertionError("readout precision/geometry")
wm=json.loads((a.root/"model.safetensors.index.json").read_text())["weight_map"]
shards={}
def source(name):
 path=a.root/wm[name]
 if path not in shards:shards[path]=Shard(path)
 sh=shards[path];t=sh.header[name]
 dt={"F32":"<f4","BF16":"<u2"}[t["dtype"]]
 arr=np.memmap(path,mode="r",dtype=dt,offset=sh.start+t["data_offsets"][0],shape=tuple(t["shape"]))
 if t["dtype"]=="BF16":return arr # caller converts small slices only
 return arr
def f32(x):
 return (np.asarray(x).astype("<u4")<<16).view("<f4") if x.dtype==np.dtype("<u2") else np.asarray(x,dtype=np.float32)
def dest(name):
 t=ts[name];dt={"F32":"<f4","BF16":"<u2"}[t["type_name"]]
 return np.memmap(a.gguf,mode="r",dtype=dt,offset=state["data_offset"]+t["offset"],shape=tuple(t["shape"]))
checks=[]
def check(name,actual,expected,atol=0):
 actual,expected=f32(actual),f32(expected)
 error=float(np.max(np.abs(actual-expected)))
 np.testing.assert_allclose(actual,expected,rtol=0,atol=atol)
 checks.append({"check":name,"values":actual.size,"max_abs_difference":error})
readout=Shard(a.root/"readout.safetensors").view("weight")
check("F32-readout-all",dest("reax.readout.weight"),readout)
for gg,hf in [("output_norm.weight","language_model.norm.weight"),("blk.0.attn_norm.weight","language_model.layers.0.input_layernorm.weight")]:
 check(gg,dest(gg),f32(source(hf))+np.float32(1))
check("embedding-two-rows",dest("token_embd.weight")[[0,236776]],source("language_model.embed_tokens.weight")[[0,236776]])
order=np.arange(48).reshape(16,3).T.reshape(-1)
check("GDN-dt-head-reorder",dest("blk.0.ssm_dt.bias"),source("language_model.layers.0.linear_attn.dt_bias")[order])
old=source("language_model.layers.0.linear_attn.in_proj_z.weight")
rows=np.array([0,128,2048,6143])
oldrows=order[rows//128]*128+(rows%128)
check("GDN-Z-head-reorder",dest("blk.0.attn_gate.weight")[rows],old[oldrows])
old=source("language_model.layers.0.linear_attn.out_proj.weight")
cols=np.array([0,128,2048,6143]);oldcols=order[cols//128]*128+(cols%128)
check("GDN-out-head-reorder",dest("blk.0.ssm_out.weight")[0,cols],old[0,oldcols])
for i in [3,63]:
 check(f"full-attn-Q-sample-L{i}",dest(f"blk.{i}.attn_q.weight")[[0,1,12287]],source(f"language_model.layers.{i}.self_attn.q_proj.weight")[[0,1,12287]])
required=["attn_norm.weight","post_attention_norm.weight","ffn_gate.weight","ffn_up.weight","ffn_down.weight"]
for i in range(64):
 for suffix in required:
  if f"blk.{i}.{suffix}" not in ts:raise AssertionError(f"missing layer{i}:{suffix}")
print(json.dumps({"status":"artifact-boundaries-passed","gpu_used":False,"model_inference_performed":False,"tensor_count":state["n_tensors"],"file_bytes":state["file_size"],"metadata":expected_meta,"checks":checks},indent=2))
