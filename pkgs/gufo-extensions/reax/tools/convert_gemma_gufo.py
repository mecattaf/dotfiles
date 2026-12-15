#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""REAX Gemma adapters on the exact native converter used by Gufo.

U is original BF16. K can be decoded rowwise from published compressed-tensors
NVFP4 directly to the GGUF writer, with no full BF16 intermediate checkpoint.
K output is W4A16 and differs from the reference W4A4 activation arithmetic.
Run large conversions on compute; --plan only inspects local small metadata.
"""
from __future__ import annotations

import argparse
from functools import partial
import json
from pathlib import Path
import struct
import sys

from convert_d3_gufo import LLAMA_REVISION,REAX_REVISION,sha

READOUT_SHA256="ccb630d849aed395b9a61cf72cd375cf6f91ccd133998df691cc7185aa82b90a"
SOURCE_REVISIONS={"utopia":"ee021e6472e50e85412aa49f0a4f393f0533a470","karpo":"2ab6b034047b35834d8e8b586479062a72b5e9a1"}


def validate_metadata(root,component):
    c=json.loads((root/"config.json").read_text());t=c["text_config"]
    expected={"model_type":"gemma4_text","hidden_size":5376,"intermediate_size":21504,"num_hidden_layers":60,"num_attention_heads":32,"num_key_value_heads":16,"head_dim":256,"sliding_window":1024,"attention_k_eq_v":True,"num_kv_shared_layers":0,"hidden_size_per_layer_input":0,"enable_moe_block":False}
    for key,value in expected.items():
        if t.get(key)!=value:raise ValueError(f"Gemma {key}: expected {value}, got {t.get(key)}")
    if t["layer_types"]!=["full_attention" if i%6==5 else "sliding_attention" for i in range(60)]:raise ValueError("unexpected Gemma layer schedule")
    for i in range(5,60,6):
        if t["per_layer_config"].get(f"{i:02d}")!={"head_dim":512,"num_key_value_heads":4}:raise ValueError("unexpected Gemma full-attention dimensions")
    dc=json.loads((root/"decision_config.json").read_text())
    if dc.get("template")!="karpo-blocks-v1" or dc.get("attention")!="bidirectional" or dc.get("readout_dtype")!="float32":raise ValueError("unexpected Gemma decision contract")
    if dc["temperatures"]!={"choice":1.0,"noul":1.0,"score":1.0}:raise ValueError("unexpected Gemma temperatures")
    if sha(root/"readout.safetensors")!=READOUT_SHA256:raise ValueError("Gemma readout bytes differ from pinned release")
    is_nvfp4=bool(c.get("quantization_config"))
    if (component=="karpo")!=is_nvfp4:raise ValueError("component/precision mismatch: release K is NVFP4, U is BF16")
    return c,dc


def plan(root,component):
    c,dc=validate_metadata(root,component)
    return {"component":component,"source_revision":SOURCE_REVISIONS[component],"release_revision":REAX_REVISION,"converter_revision":LLAMA_REVISION,"precision":"NVFP4-dequantized-BF16-W4A16" if component=="karpo" else "BF16-original","readout":{"name":"reax.readout.weight","shape":[255,5376],"dtype":"F32","sha256":READOUT_SHA256},"template":"karpo-blocks-v1","attention":"global-bidirectional,sliding-causal-1024","layers":60,"native_converter_preserves":["Gemma4 per-layer KV-head and head-width metadata","proportional full-attention RoPE frequencies","unchanged Gemma4 RMSNorm weights (no Qwen-style +1)","Gemma4 layer scalars, K=V geometry, tied input embedding"],"full_bf16_intermediate":False,"activation_quantization_reproduced":False}


def make_model_class(llama):
    import subprocess
    revision=subprocess.run(["git","-C",str(llama),"rev-parse","HEAD"],check=True,capture_output=True,text=True).stdout.strip()
    if revision!=LLAMA_REVISION:raise ValueError("native converter revision mismatch")
    subprocess.run(["git","-C",str(llama),"diff","--quiet",LLAMA_REVISION,"--","conversion","gguf-py"],check=True)
    sys.path[:0]=[str(llama),str(llama/"gguf-py")]
    import gguf
    import numpy as np
    import torch
    from conversion.gemma import Gemma4Model
    from nvfp4_reference import preflight,dequantize

    class ReaxGemmaModel(Gemma4Model):
        model_arch=gguf.MODEL_ARCH.GEMMA4
        vocab_export_only=False

        def index_tensors(self,remote_hf_model_id=None):
            if self.vocab_export_only:return {}
            return super().index_tensors(remote_hf_model_id)

        def dequant_model(self):
            if self.component!="karpo":
                return super().dequant_model()
            # Native converter preserves NVFP4 by default; this missing W4A16
            # contract is the only custom numerical path. Its row-chunk writer
            # is native gguf.LazyChunkedTensor, same as the Inkling converter.
            _,_,_,tensors,projections=preflight(self.dir_model)
            self.chunked={};self.activation_scales={}
            for base in projections:
                source=base+"weight_packed"
                filtered=source.replace("language_model.","")
                if filtered not in self.model_tensors:continue # unused vision
                target=filtered.removesuffix("_packed")
                def view(suffix,base=base):
                    key=base+suffix;sh,_=tensors[key];return sh.view(key)
                pk,sc=view("weight_packed"),view("weight_scale")
                wg=float(view("weight_global_scale")[0]);n,k2=pk.shape
                def chunk(start,stop,pk=pk,sc=sc,wg=wg):
                    return dequantize(pk[start:stop],sc[start:stop],wg)
                chunks=[partial(chunk,i,min(i+self.chunk_rows,n)) for i in range(0,n,self.chunk_rows)]
                self.chunked[target]=gguf.LazyChunkedTensor(chunks,(n,k2*2),np.float32)
                self.model_tensors[target]=lambda shape=(n,k2*2):torch.empty(shape,dtype=torch.float32,device="meta")
                for suffix in ("weight_packed","weight_scale","weight_global_scale","input_global_scale"):
                    del self.model_tensors[(base+suffix).replace("language_model.","")]
                self.activation_scales[target]=float(view("input_global_scale")[0])
            if len(self.chunked)!=410:raise ValueError(f"expected410 quantized text projections, found{len(self.chunked)}")

        def modify_tensors(self,data,name,bid):
            if name in getattr(self,"chunked",{}):
                yield self.map_tensor_name(name),self.chunked[name]
                return
            yield from super().modify_tensors(data,name,bid)

        def set_gguf_parameters(self):
            super().set_gguf_parameters()
            w=self.gguf_writer
            for key,value in {"reax.checkpoint":self.component,"reax.part":self.component,"reax.template":"karpo-blocks-v1","reax.attention":"bidirectional","reax.source_revision":SOURCE_REVISIONS[self.component],"reax.release_revision":REAX_REVISION,"reax.converter_revision":LLAMA_REVISION,"reax.precision":"NVFP4-dequantized-BF16-W4A16" if self.component=="karpo" else "BF16-original","reax.readout_sha256":READOUT_SHA256}.items():w.add_string(key,value)
            w.add_array("reax.answer_codes",self.decision["codes"])
            w.add_array("reax.answer_token_ids",self.decision["token_ids"])
            w.add_uint32("reax.layer_executions",60)

        def prepare_tensors(self):
            super().prepare_tensors()
            path=self.dir_model/"readout.safetensors"
            with path.open("rb") as f:
                n=struct.unpack("<Q",f.read(8))[0];h=json.loads(f.read(n));t=h["weight"]
                if t["dtype"]!="F32" or t["shape"]!=[255,5376]:raise ValueError("unexpected Gemma readout geometry")
                a,b=t["data_offsets"];f.seek(8+n+a);raw=f.read(b-a)
            arr=np.frombuffer(raw,dtype="<f4").reshape(255,5376).copy()
            self.gguf_writer.add_tensor("reax.readout.weight",arr,raw_dtype=gguf.GGMLQuantizationType.F32)

    return ReaxGemmaModel,gguf


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path);p.add_argument("--component",required=True,choices=list(SOURCE_REVISIONS))
    p.add_argument("--llama-source",type=Path);p.add_argument("--output",type=Path)
    p.add_argument("--plan",action="store_true");p.add_argument("--vocab-only",action="store_true")
    p.add_argument("--use-temp-file",action="store_true",help="Native converter spool; doubles peak artifact disk use")
    p.add_argument("--chunk-rows",type=int,default=64)
    a=p.parse_args();record=plan(a.root,a.component)
    if a.plan:print(json.dumps(record,indent=2));return
    if not a.llama_source or not a.output:p.error("conversion needs--llama-source and--output")
    if a.chunk_rows<1:p.error("chunk-rows must be positive")
    if a.output.exists():raise FileExistsError(a.output)
    Model,gguf=make_model_class(a.llama_source)
    Model.vocab_export_only=a.vocab_only
    c,dc=validate_metadata(a.root,a.component)
    c.pop("quantization_config",None) # explicit dequantized W4A16, not native NVFP4 repack
    m=Model(a.root,gguf.LlamaFileType.MOSTLY_BF16,a.output,hparams=c,use_temp_file=a.use_temp_file,model_name="REAX "+a.component+" native BF16")
    m.component=a.component;m.chunk_rows=a.chunk_rows;m.decision=dc
    if a.vocab_only:m.write_vocab()
    else:m.write()
    import torch,numpy,transformers,platform
    receipt={**record,"output":str(a.output),"sha256":sha(a.output),"vocab_only":a.vocab_only,"use_temp_file":a.use_temp_file,"input_global_scales":getattr(m,"activation_scales",{}),"environment":{"python":platform.python_version(),"torch":torch.__version__,"numpy":numpy.__version__,"transformers":transformers.__version__},"adapter_sha256":sha(Path(__file__)),"input_metadata_sha256":{n:sha(a.root/n) for n in ["config.json","decision_config.json","model.safetensors.index.json","readout.safetensors","tokenizer.json"]}}
    a.output.with_suffix(a.output.suffix+".conversion.json").write_text(json.dumps(receipt,indent=2)+"\n")


if __name__=="__main__":main()
