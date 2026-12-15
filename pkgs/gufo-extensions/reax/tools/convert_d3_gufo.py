#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Thin D3-Ultra adapter around Gufo's pinned llama.cpp Qwen3.5 converter.

No model repository code is executed. Run conversion on strix-coordinator.
Only --plan is light enough for NAS. The first artifact is BF16+F32 readout;
it is not the online-FP8 arithmetic used by REAX's Blackwell reference.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

LLAMA_REVISION = "1579b02545274244eb159d204218d8dfab37baf0"
REAX_REVISION = "5fe7ccea482bc7d63c65296eae1df5763ce04564"
D3_REVISION = "3ac9ff15579ca9193a0d44f4fa9056f2ea62731d"
READOUT_SHA256 = "a60b7a43b4d5698c426338695daf1ce02d6e8c536ce56a980664330246ee88d7"


def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()


def validate_metadata(root):
    c=json.loads((root/"config.json").read_text())
    t=c.get("text_config",{})
    expected={"model_type":"qwen3_5_text","hidden_size":5120,"intermediate_size":17408,"num_hidden_layers":64,"num_attention_heads":24,"num_key_value_heads":4,"head_dim":256,"linear_num_key_heads":16,"linear_num_value_heads":48,"linear_key_head_dim":128,"linear_value_head_dim":128,"linear_conv_kernel_dim":4,"full_attention_interval":4}
    for key,value in expected.items():
        if t.get(key)!=value:raise ValueError(f"D3 {key}: expected {value}, got {t.get(key)}")
    if t.get("layer_types") != ["full_attention" if i%4==3 else "linear_attention" for i in range(64)]:
        raise ValueError("unexpected D3 attention layer order")
    if any("loop" in k for k in c) or any("loop" in k for k in t):
        raise ValueError("this adapter supports the released 64-once D3 checkpoint only")
    dc=json.loads((root/"decision_config.json").read_text())
    for key,value in {"format_id":"d3-code-readout-v1","prompt":"d3","prompt_layout":"header-v1","attention_mode":"prefix_bidir","readout_dtype":"float32","pooling":"last"}.items():
        if dc.get(key)!=value:raise ValueError(f"unexpected D3 decision contract {key}")
    if len(dc.get("codes",[]))!=255 or len(dc.get("token_ids",[]))!=255:
        raise ValueError("D3 needs the published 255 answer codes")
    if sha(root/"readout.safetensors")!=READOUT_SHA256:
        raise ValueError("readout bytes differ from the pinned REAX D3 component")
    return c,dc


def inspect_plan(root):
    c,dc=validate_metadata(root)
    wm=json.loads((root/"model.safetensors.index.json").read_text())["weight_map"]
    text={k:v for k,v in wm.items() if k.startswith("language_model.") or k.startswith("model.language_model.")}
    return {"checkpoint":"d3-ultra","source_revision":D3_REVISION,"release_revision":REAX_REVISION,"converter_revision":LLAMA_REVISION,"execution_layers":list(range(64)),"attention":"prefix_bidir","precision":"BF16 projections/embeddings; F32 norms/readout","text_tensor_count":len(text),"source_shards":sorted(set(text.values())),"readout":{"name":"reax.readout.weight","shape":[255,5120],"dtype":"F32","sha256":READOUT_SHA256},"native_transforms":["Qwen3.5 grouped-to-tiled value-head permutation for QKV/V, Z, alpha/beta, conv, A_log/dt, out projection","RMS norm HF+1 conversion except GatedDeltaNet norm","A_log -> -exp(A_log)","preserve separate QKV/Z and alpha/beta tensors required by the PPLX-derived engine","drop unused multimodal towers, LM head, MTP; retain full input embedding table"],"question_count_temperature":dc["temperature_by_questions"],"output_names":["token_embd.weight","output_norm.weight","reax.readout.weight","blk.N.*"]}


def build_converter(llama):
    rev=subprocess.run(["git","-C",str(llama),"rev-parse","HEAD"],check=True,text=True,capture_output=True).stdout.strip()
    if rev!=LLAMA_REVISION:raise ValueError(f"converter pin mismatch: {rev}")
    subprocess.run(["git","-C",str(llama),"diff","--quiet",LLAMA_REVISION,"--","conversion","gguf-py"],check=True)
    sys.path[:0]=[str(llama),str(llama/"gguf-py")]
    import gguf
    import numpy as np
    from conversion.qwen import Qwen3_5TextModel

    class D3GufoModel(Qwen3_5TextModel):
        model_arch=gguf.MODEL_ARCH.QWEN35
        no_mtp=True
        # New llama.cpp fuses these pairs; PPLX Engine loads the old separate
        # tensor names. Reuse its reorder/math while disabling only fusion.
        _SHARED_INPUT_MERGES=()

        @classmethod
        def filter_tensors(cls,item):
            name,_=item
            if name in ("lm_head.weight","model.lm_head.weight"):
                return None
            return super().filter_tensors(item)

        def set_gguf_parameters(self):
            super().set_gguf_parameters()
            w=self.gguf_writer
            w.add_string("reax.checkpoint","d3-ultra")
            w.add_string("reax.attention","prefix_bidir")
            w.add_string("reax.source_revision",D3_REVISION)
            w.add_string("reax.release_revision",REAX_REVISION)
            w.add_string("reax.converter_revision",LLAMA_REVISION)
            w.add_string("reax.prompt_layout","header-v1")
            w.add_string("reax.readout_sha256",READOUT_SHA256)
            w.add_uint32("reax.layer_executions",64)
            w.add_array("reax.answer_codes",self.decision["codes"])
            w.add_array("reax.answer_token_ids",self.decision["token_ids"])
            w.add_array("reax.temperature_bounds",self.decision["temperature_by_questions"]["max_questions"])
            w.add_array("reax.temperatures",self.decision["temperature_by_questions"]["temperature"])

        def prepare_tensors(self):
            super().prepare_tensors()
            path=self.dir_model/"readout.safetensors"
            with path.open("rb") as f:
                n=struct.unpack("<Q",f.read(8))[0];h=json.loads(f.read(n))
                if list(h)!=["weight"] or h["weight"]["dtype"]!="F32" or h["weight"]["shape"]!=[255,5120]:
                    raise ValueError("pinned D3 readout has unexpected geometry")
                a,b=h["weight"]["data_offsets"]
                f.seek(8+n+a);raw=f.read(b-a)
            readout=np.frombuffer(raw,dtype="<f4").reshape(255,5120).copy()
            self.gguf_writer.add_tensor("reax.readout.weight",readout,raw_dtype=gguf.GGMLQuantizationType.F32)

    return D3GufoModel,gguf


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path);p.add_argument("--llama-source",type=Path)
    p.add_argument("--output",type=Path);p.add_argument("--plan",action="store_true")
    p.add_argument("--vocab-only",action="store_true")
    p.add_argument("--use-temp-file",action="store_true",help="Native converter spool; lowers retained memory but uses a second output-sized disk file")
    a=p.parse_args()
    plan=inspect_plan(a.root)
    if a.plan:
        print(json.dumps(plan,indent=2));return
    if not a.llama_source or not a.output:p.error("conversion needs --llama-source and --output")
    if a.output.exists():raise FileExistsError(a.output)
    Model,gguf=build_converter(a.llama_source)
    c,dc=validate_metadata(a.root)
    # Native converter does not register Qwen3_5Model. The actual immutable
    # config is retained on disk; only its in-memory architecture dispatch is
    # adapted to the same underlying text model, with MTP explicitly off.
    c["architectures"]=["Qwen3_5ForConditionalGeneration"]
    model=Model(a.root,gguf.LlamaFileType.MOSTLY_BF16,a.output,hparams=c,model_name="D3-Ultra REAX native BF16",use_temp_file=a.use_temp_file)
    model.decision=dc
    if a.vocab_only:model.write_vocab()
    else:model.write()
    import torch,numpy,transformers,platform
    receipt={**plan,"output":str(a.output),"sha256":sha(a.output),"vocab_only":a.vocab_only,"use_temp_file":a.use_temp_file,"environment":{"python":platform.python_version(),"torch":torch.__version__,"numpy":numpy.__version__,"transformers":transformers.__version__},"adapter_sha256":sha(Path(__file__)),"input_metadata_sha256":{n:sha(a.root/n) for n in ["config.json","decision_config.json","model.safetensors.index.json","readout.safetensors","tokenizer.json"]}}
    a.output.with_suffix(a.output.suffix+".conversion.json").write_text(json.dumps(receipt,indent=2)+"\n")


if __name__=="__main__":main()
