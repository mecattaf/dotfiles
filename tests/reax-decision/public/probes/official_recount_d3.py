import json,sys
sys.path.insert(0,"/mnt/library/weights/reax-1.4-release/engine")
from transformers import AutoTokenizer
from engine import d3_contract, qwen_natives
M="/mnt/library/weights/reax-1.4-release/part-d3u"
tok=AutoTokenizer.from_pretrained(M); cfg=json.load(open(M+"/decision_config.json"))
T=qwen_natives.D3UTemplate(tok,cfg)
nat={json.loads(l)["id"]:json.loads(l)["rows"][0] for l in open("/tmp/reax-gpu-qualification/s2/out/mm.dump.jsonl")}
for l in open("/tmp/reax-gpu-qualification/s2/out/mm.requests.jsonl"):
    r=json.loads(l);q=r["request"]
    rows,info=T.encode_request(q["state"],q["questions"])
    ids,n,sb=next(iter(rows.values()))
    text=qwen_natives.d3u_render(tok,q["state"],d3_contract.normalize_question(next(iter(q["questions"].values()))).rendered,T.codes,qwen_natives.d3u_header(q["questions"]))
    p=nat[r["id"]]["prompt"]
    print(r["id"],"official ids",len(ids),"native",len(nat[r["id"]]["ids"]),"text equal",text==p, "len",len(text),len(p))
    if text!=p:
        i=next(i for i,(a,b) in enumerate(zip(text,p)) if a!=b); print(" diff at",i,repr(text[i-10:i+20]),repr(p[i-10:i+20]))
    else:
        o=ids; n2=nat[r["id"]]["ids"]
        i=next((i for i,(a,b) in enumerate(zip(o,n2)) if a!=b),None); print(" first id diff",i, [tok.decode([x]) for x in o[i:i+4]] if i is not None else '', [tok.decode([x]) for x in n2[i:i+4]] if i is not None else '')
