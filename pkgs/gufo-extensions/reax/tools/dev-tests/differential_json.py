#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check request-value rendering against Python's actual json.dumps semantics."""
import argparse
import json
import math
from pathlib import Path
import random
import struct
import subprocess
p=argparse.ArgumentParser();p.add_argument('--probe',type=Path,required=True);a=p.parse_args()
cases=['1','1.0','1e0','1e+15','1e16','1e-4','1e-5','-0','-0.0','12345678901234567890123456789012345678901234567890',
       '{"number":1e0,"tiny":-0.0,"nested":[false,null,"café ☃",{"n":100000000000000000000000000000001}]}',
       '["\\u2028","\\u2029","a\\u0000b","\\u00e9",1.234567890123456e+17]']
r=random.Random(632114)
for i in range(5000):
    value=struct.unpack('!d',r.randbytes(8))[0]
    if math.isfinite(value): cases.append(json.dumps(value))
proc=subprocess.run([str(a.probe)],input=''.join(v+'\n' for v in cases),text=True,capture_output=True,check=True)
lines=proc.stdout.split('\n')[:-1] # do not split Unicode U+2028 as a record boundary
assert len(lines)==len(cases),(len(lines),len(cases),proc.stderr)
for raw,got in zip(cases,lines):
    expected=json.dumps(json.loads(raw),ensure_ascii=False)
    assert got==expected,(raw,expected,got)
print(json.dumps({'cases':len(cases),'pass':True,'reference':'Python json.loads + json.dumps(ensure_ascii=False)'}))
