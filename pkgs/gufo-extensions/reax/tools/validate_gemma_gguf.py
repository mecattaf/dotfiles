#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CPU inspection of Gemma derivative boundaries; no model inference/GPU."""
import argparse
import importlib.util
import json
from pathlib import Path
import numpy as np
from nvfp4_reference import Shard,dequantize,bf16_bits

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("root",type=Path);p.add_argument("gguf",type=Path);p.add_argument("--component",required=True,choices=["utopia","karpo"])
p.add_argument("--gufo-parser",type=Path,required=True);a=p.parse_args()
spec=importlib.util.spec_from_file_location("gufo_gguf",a.gufo_parser);g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
s=g.parse_gguf(a.gguf);ts={t["name"]:t for t in s["tensors"]};m=s["user_kv"]
expected={"reax.part":a.component,"reax.template":"karpo-blocks-v1","reax.attention":"bidirectional","reax.release_revision":"5fe7ccea482bc7d63c65296eae1df5763ce04564","gemma4.block_count":60,"gemma4.embedding_length":5376,"gemma4.attention.key_length":512,"gemma4.attention.key_length_swa":256,"gemma4.attention.sliding_window":1024,"gemma4.rope.freq_base":1000000.0,"gemma4.rope.freq_base_swa":10000.0,"gemma4.rope.dimension_count":512,"gemma4.rope.dimension_count_swa":256}
for k,v in expected.items():
 if m.get(k)!=v:raise AssertionError((k,m.get(k),v))
if m.get("gemma4.attention.head_count_kv")!=[4 if i%6==5 else 16 for i in range(60)]:raise AssertionError("per-layer KV heads")
if ts["reax.readout.weight"]["shape"]!=[255,5376] or ts["reax.readout.weight"]["type_name"]!="F32":raise AssertionError("F32 readout shape")
wm=json.loads((a.root/"model.safetensors.index.json").read_text())["weight_map"];shards={}
def src(name):
 if name not in wm and name.startswith("model."):
  name=name.removeprefix("model.") # U's original HF tree has no outer model wrapper; K compressed-tensors does.
 path=a.root/wm[name]
 if path not in shards:shards[path]=Shard(path)
 sh=shards[path];t=sh.header[name];dt={"F32":"<f4","BF16":"<u2","F8_E4M3":"u1","U8":"u1"}[t["dtype"]]
 return np.memmap(path,mode="r",dtype=dt,offset=sh.start+t["data_offsets"][0],shape=tuple(t["shape"]))
def dst(name):
 t=ts[name];dt={"F32":"<f4","BF16":"<u2"}[t["type_name"]]
 return np.memmap(a.gguf,mode="r",dtype=dt,offset=s["data_offset"]+t["offset"],shape=tuple(t["shape"]))
def f32(x):return (np.asarray(x).astype("<u4")<<16).view("<f4") if x.dtype==np.dtype("<u2") else np.asarray(x,dtype=np.float32)
checks=[]
def eq(label,x,y):
 np.testing.assert_array_equal(x,y);checks.append({"check":label,"values":int(np.size(x)),"max_abs_difference":0})
eq("all-F32-readout",dst("reax.readout.weight"),Shard(a.root/"readout.safetensors").view("weight"))
eq("proportional-global-RoPE-factors",dst("rope_freqs.weight"),np.array([1]*64+[1e30]*192,dtype=np.float32))
for gg,hf in [("output_norm.weight","model.language_model.norm.weight"),("blk.0.attn_norm.weight","model.language_model.layers.0.input_layernorm.weight"),("blk.5.attn_k_norm.weight","model.language_model.layers.5.self_attn.k_norm.weight")]:
 eq(gg,dst(gg),f32(src(hf)))
eq("embedding-source-BF16-rows",dst("token_embd.weight")[[0,236776]],src("model.language_model.embed_tokens.weight")[[0,236776]])
for layer in [0,5,59]:
 for name,gg in [("self_attn.q_proj","attn_q"),("self_attn.k_proj","attn_k"),("mlp.down_proj","ffn_down")]:
  base=f"model.language_model.layers.{layer}.{name}.";out=dst(f"blk.{layer}.{gg}.weight");rows=np.array([0,out.shape[0]-1])
  if a.component=="karpo":
   want=bf16_bits(dequantize(src(base+"weight_packed")[rows],src(base+"weight_scale")[rows],float(src(base+"weight_global_scale")[0])))
  else:want=src(base+"weight")[rows]
  eq(f"L{layer}-{gg}-edge-rows",out[rows],want)
for i in range(60):
 if i%6==5 and f"blk.{i}.attn_v.weight" in ts:raise AssertionError("full Gemma layers must use K=V")
 if i%6!=5 and f"blk.{i}.attn_v.weight" not in ts:raise AssertionError("sliding Gemma layers need separate V")
print(json.dumps({"status":"artifact-boundaries-passed","component":a.component,"gpu_used":False,"model_inference_performed":False,"file_bytes":s["file_size"],"tensor_count":s["n_tensors"],"checks":checks},indent=2))
