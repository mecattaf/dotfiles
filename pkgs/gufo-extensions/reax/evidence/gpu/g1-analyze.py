import json,sys,statistics as st
def load(p): return {r['id']:r for r in map(json.loads,open(p)) if r.get('id')}
def vec(x):
    if isinstance(x,dict):
        ks=sorted(x,key=lambda k:(int(k.split('_')[-1]) if k.split('_')[-1].isdigit() else 0,k)); return [x[k] for k in ks]
    return list(x)
def dist(A,B):
    d=[];flips=[];n=0;fl=0;rows=0
    for i in A:
        if i not in B: continue
        rows+=1
        for q in A[i]:
            if q not in B[i]: continue
            x,y=A[i][q],B[i][q]
            if isinstance(x,dict) and isinstance(y,dict):
                if set(x)!=set(y): flips.append((i,q,'KEYS'));continue
                ks=sorted(x); a=[x[k] for k in ks]; b=[y[k] for k in ks]
            else: a,b=vec(x),vec(y)
            if len(a)!=len(b): flips.append((i,q,'LEN',len(a),len(b)));continue
            d+= [abs(x-y) for x,y in zip(a,b)]; n+=1
            if a.index(max(a))!=b.index(max(b)):
                s=sorted(b,reverse=True); flips.append((i,q,round(s[0]-(s[1] if len(s)>1 else 0),4)));fl+=1
    d.sort(); 
    return dict(rows=rows,units=n,mean=sum(d)/len(d) if d else None,p99=d[int(.99*(len(d)-1))] if d else None,max=d[-1] if d else None,flips=fl,flip_detail=flips[:10])
def probs(r): return r['probabilities']
if __name__=='__main__':
    row=load('/tmp/g1-d3row.jsonl'); stt=load('/tmp/g1-d3state.jsonl'); off=load('/tmp/g1-pset.official.jsonl')
    def pa(a):
        return a['probabilities'] if 'probabilities' in a else [1-a['noul'],a['noul']]
    P=lambda R:{i:{q:pa(a) for q,a in r['response']['answers'].items() if 'probabilities' in a or 'noul' in a} for i,r in R.items() if r.get('response')}
    def po(v): return v if isinstance(v,dict) else v
    O=lambda part:{i:{q:(v if not isinstance(v,(int,float)) else [1-v,v]) for q,v in r['part_probabilities'][part].items()} for i,r in off.items() if r.get('part_probabilities')}
    out={'d3_row_vs_state_once':dist(P(row),P(stt)),'d3_row_vs_published':dist(P(row),O('d3u')),'d3_state_vs_published':dist(P(stt),O('d3u'))}
    print(json.dumps(out,indent=1))
    json.dump(out,open('/tmp/g1work/d3-analysis.json','w'),indent=1)
