#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reuse the installed compute reference closure, parsing its wrapper as data."""
import os,re,shlex,sys
from pathlib import Path
p=Path.home()/".local/state/nix/profiles/granite-docling/bin/granite-docling"
lines=p.read_text().splitlines()
pp=[shlex.split(l.removeprefix("export "))[0].partition("=")[2] for l in lines if l.startswith("export PYTHONPATH=")]
ex=[shlex.split(l)[1] for l in lines if l.startswith("exec ")]
lp=[m.group(1) for l in lines if (m:=re.fullmatch(r"LD_LIBRARY_PATH='([^']+)'\$LD_LIBRARY_PATH",l))]
if len(pp)!=1 or len(ex)!=1:raise SystemExit("unfamiliar reference wrapper")
env=os.environ.copy()
env["PYTHONPATH"]=pp[0]
env["LD_LIBRARY_PATH"]=":".join(lp)
env.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",TOKENIZERS_PARALLELISM="false",PYTHONNOUSERSITE="1",HIP_VISIBLE_DEVICES="",ROCR_VISIBLE_DEVICES="",CUDA_VISIBLE_DEVICES="")
env.update(OMP_NUM_THREADS="4",MKL_NUM_THREADS="4",OPENBLAS_NUM_THREADS="4")
for k in list(env):
 if k.startswith(("HF_TOKEN","HUGGING_FACE","GH_","GITHUB_","ANTHROPIC","OPENAI")):del env[k]
os.execve(ex[0],[ex[0],*sys.argv[1:]],env)
