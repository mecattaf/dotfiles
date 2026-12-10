#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare the native probe to the pinned, unmodified upstream torch-free mix."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import random
import subprocess
import sys

p=argparse.ArgumentParser()
p.add_argument('--upstream',type=Path,required=True)
p.add_argument('--probe',type=Path,required=True)
a=p.parse_args()
spec=importlib.util.spec_from_file_location('reax14_upstream',a.upstream)
u=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=u
spec.loader.exec_module(u)
rng=random.Random(632114)
cases=[]
for i in range(160):
    n=2+i%13
    keys=['z','a']+[f'key{j}' for j in range(2,n)]
    question={'type':['choice','noul','score'][i%3]}
    if question['type']=='choice': question['criteria']={k:k for k in keys}
    elif question['type']=='score': question['criteria']=[str(j) for j in range(n)]
    qs={'q':question}
    keys=u.canonical_keys(question)
    parts=[]
    # Exercise released equal weights and the generic mixture primitive, plus
    # partial coverage subsets. Request-wide refusal is covered by C++ tests.
    for name in ['utopia','karpo','d3u'][:1+i%3]:
        raw=[rng.random() for _ in keys]
        if i%17==0: raw=[1.0]*len(keys) # lexical tie handling
        dist={k:x/math.fsum(raw) for k,x in zip(keys,raw)}
        parts.append({'name':name,'weight':1.0 if i%2 else rng.uniform(.1,2), 'distributions':{'q':dist}})
    cases.append({'request':{'state':'fixed CPU comparison','questions':qs},'parts':parts})
proc=subprocess.run([str(a.probe)],input=''.join(json.dumps(c)+'\n' for c in cases),text=True,capture_output=True,check=True)
lines=proc.stdout.splitlines()
assert len(lines)==len(cases)
max_error=0.0
for case,line in zip(cases,lines):
    expected=u.mix(case['request']['questions'], {v['name']:v['distributions'] for v in case['parts']},{v['name']:v['weight'] for v in case['parts']})
    got=json.loads(line)['answers']
    for qid,answer in expected.items():
        assert got[qid]['type']==answer['type']
        if 'choice' in answer: assert got[qid]['choice']==answer['choice'],(expected,got)
        for field in ('score','noul'):
            if field in answer:
                delta=abs(got[qid][field]-answer[field]); max_error=max(max_error,delta); assert delta<1e-12
        for key,value in answer.get('probabilities',{}).items():
            delta=abs(got[qid]['probabilities'][key]-value); max_error=max(max_error,delta); assert delta<1e-12
print(json.dumps({'cases':len(cases),'upstream_revision':'2cccfee650459a3f49fdf33cef1080ac12ac55f6','max_absolute_error':max_error,'pass':True}))
