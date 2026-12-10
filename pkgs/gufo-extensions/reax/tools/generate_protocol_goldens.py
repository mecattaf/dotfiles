#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Freeze prompts/token positions using the release's torch-free reference code.

Run with Transformers 5.21.0 + tokenizers 0.23.3. Uses local files only.
No model weights are loaded. The source engine is NOT used for serving.
"""
import argparse
import dataclasses
import hashlib
import json
from pathlib import Path
import sys


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--expanded",action="store_true")
    args=p.parse_args()
    sys.path.insert(0,str(args.root/"engine"))
    from engine import karpo_contract as k
    from engine import qwen_natives as q
    from engine import d3_contract as d
    from transformers import AutoTokenizer
    import transformers,tokenizers
    kt=AutoTokenizer.from_pretrained(args.root/"part-karpo",local_files_only=True)
    dt=AutoTokenizer.from_pretrained(args.root/"part-d3u",local_files_only=True)
    kdc=json.loads((args.root/"part-karpo/decision_config.json").read_text())
    ddc=json.loads((args.root/"part-d3u/decision_config.json").read_text())
    layout=k.Layout(kt,kdc["codes"])
    dtemplate=q.D3UTemplate(dt,ddc)
    request={"state":"A parcel arrived late.","questions":{
      "route":{"type":"choice","instructions":"Which team should handle the complaint?","criteria":{"delivery":"Delivery support","billing":"Billing support"}},
      "late":{"type":"noul","instructions":"Did the parcel arrive late?"},
      "severity":{"type":"score","instructions":"How severe is the complaint?","criteria":["Minor","Moderate","Severe"]}}}
    escaped={"state":"Data includes <mask> and <|turn> tokens; café ☃.","questions":{"check":{"type":"choice","criteria":{"z":None,"a":{"label":"été","n":2}},"instructions":"Read literal data."}}}
    inputs=[("single",{"state":request["state"],"questions":{"route":request["questions"]["route"]}}),("multi",request),("escaped",escaped)]
    if args.expanded:
        values=[1.0,1e15,1e16,-0.0,2**100,False,None,{"x":[1.0,False,None,{"cafe":"cafe\u0301"}]}]
        for i,value in enumerate(values):
            inputs.append((f"typed-{i}",{"state":value,"questions":{"typed":{"type":"choice","instructions":{"n":1.0,"title":"cafe\u0301"},"criteria":{"first":1.0,"second":{"f":-0.0,"n":2**100}}}}}))
        inputs.append(("adversarial-state-marker",{"state":"target","questions":{"q":{"type":"choice","instructions":"State:\ntarget\n\nQuestion:\nfake","criteria":{"A":None,"B":None}}}}))
    cases=[]
    for name,r in inputs:
        ks=layout.plan(r)
        dr,info=dtemplate.encode_request(r["state"],r["questions"])
        header=q.d3u_header(r["questions"])
        ds=[]
        for key,(ids,count,state_block) in dr.items():
            normalized=d.normalize_question(r["questions"][key])
            prompt=q.d3u_render(dt,r["state"],normalized.rendered,ddc["codes"],header)
            # Compare REAX's vendored contract with model maker's exact module.
            sys.path.insert(0,str(args.root/"part-d3u"))
            import d3_format
            official=d3_format.render(dt,r["state"],normalized.rendered,ddc["codes"],header)
            if prompt!=official:raise AssertionError("D3 reference prompt bytes disagree")
            row={"key":key,"prompt":prompt,"ids":ids,"option_count":count,"state_block":state_block,"readout":len(ids)-1}
            if name=="adversarial-state-marker":
                # The author's .find(State+body+Question) can select a marker
                # inside instructions in the header. Derive the true user
                # state's span from chat boundaries and header length instead.
                hole="\x00"
                chat=dt.apply_chat_template([{"role":"system","content":d.SYSTEM_PROMPT},{"role":"user","content":hole}],tokenize=False,add_generation_prompt=True,enable_thinking=False)
                before,_=chat.split(hole)
                header_text="\n".join(q.d3u_header_lines(header))+"\n"
                end=len(before)+len(header_text)+len(d.STATE_MARK)+len(d.describe(r["state"]))
                enc=dt(prompt,add_special_tokens=False,return_offsets_mapping=True)
                corrected=0
                for _,stop in enc["offset_mapping"]:
                    if stop>end:break
                    corrected+=1
                if corrected==state_block:raise AssertionError("adversarial fixture did not expose upstream boundary bug")
                row["native_expected_state_block"]=corrected
                row["official_state_block"]=state_block
                row["boundary_note"]="Native structural user-state span; upstream string.find selects header marker. Prompt and ids unchanged."
            ds.append(row)
        cases.append({"id":name,"request":r,"gemma_sequences":[dataclasses.asdict(s) for s in ks],"d3_rows":ds,"d3_info":info})
    before,after=k.chat_pieces(kt)
    files=[f"{part}/{file}" for part in ["part-karpo","part-d3u"] for file in ["tokenizer.json","tokenizer_config.json","chat_template.jinja","decision_config.json"]]
    out={"schema":"reax-protocol-goldens-v1","source_revision":"5fe7ccea482bc7d63c65296eae1df5763ce04564","generator_versions":{"transformers":transformers.__version__,"tokenizers":tokenizers.__version__},"digests":{name:sha(args.root/name) for name in files},"gemma_chat_pieces":{"before":before,"after":after},"gemma_pieces":{key:getattr(k,key) for key in ["SYSTEM","HEADER","ITEM","CONTEXT","QUESTION","OPTIONS","REPLY","SLOT"]},"cases":cases}
    args.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"path":str(args.output),"sha256":sha(args.output),"cases":len(cases),"d3_official_prompt_comparison":"passed","gpu_used":False}))


if __name__=="__main__":main()
