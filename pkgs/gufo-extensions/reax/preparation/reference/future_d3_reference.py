#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One-shot future D3 development oracle, never run while GPU is occupied.

This CLI delegates loading, prompts, masks, forward and answers to the shipped
D3 runtime. No server, model implementation, service, polling or lock wrapper.
Run only using the documented existing flock + runtime-test GPU command.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import sys

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-gpu',action='store_true',help='explicitly enable this future GPU command')
    p.add_argument('--release',type=Path,required=True)
    p.add_argument('--transformers-source',type=Path,required=True)
    p.add_argument('--source-manifest',type=Path,default=Path(__file__).with_name('reference-sources.json'))
    p.add_argument('--state-once',choices=('0','1'),required=True)
    p.add_argument('--request',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if not a.run_gpu:p.error('future GPU command: --run-gpu is required')
    if socket.gethostname()!='strix-coordinator':p.error('must run on strix-coordinator')
    if not Path('/dev/kfd').exists():p.error('use runtime-test --allow-gpu with the selected render node')
    pins=json.loads(a.source_manifest.read_text())
    for root,files in ((a.release,pins['release_files']),(a.transformers_source,pins['transformers_files'])):
        for relative,expected in files.items():
            if sha(root/relative)!=expected:raise ValueError(f'pinned source mismatch: {root/relative}')
    request=json.loads(a.request.read_text())
    if set(request)!= {'state','questions'}:p.error('text-only request must contain exactly state and questions')
    # compute_python supplies a GPU-hidden closure by default. Only this
    # explicitly requested GPU diagnostic removes visibility overrides, before
    # importing torch; the main CPU fixture generator always requires them empty.
    for key in ('HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','CUDA_VISIBLE_DEVICES'):
        os.environ.pop(key,None)
    os.environ.update(D3_FAST='0',D3_FUSED='0',D3_STATE_ONCE=a.state_once)
    sys.path.insert(0,str(a.transformers_source.resolve()))
    sys.path.insert(0,str(a.release/'part-d3u'))
    import torch
    import transformers
    import d3_runtime as d3
    if transformers.__version__!='5.17.0':raise RuntimeError('wrong Transformers version')
    if not getattr(torch.version,'hip',None):raise RuntimeError('expected ROCm Torch')
    kernels=d3.kernel_report()
    for name in ('torch_chunk_gated_delta_rule','causal_conv1d_fn'):
        if kernels.get(name)!='torch-reference':raise RuntimeError(f'not the generic Torch reference: {kernels}')
    torch.set_num_threads(4)
    # This constructor and system_one are upstream, not reimplemented inference.
    model=d3.D3.from_pretrained(str(a.release/'part-d3u'),device='cuda:0',local_files_only=True,
                               verify='fast',permutation_average=False)
    result=model.system_one(**request)
    torch.cuda.synchronize()
    output={'schema':'reax-upstream-d3-reference-v1','reax_engine_revision':pins['reax_engine_revision'],
        'release_revision':pins['release_revision'],'source_manifest_sha256':sha(a.source_manifest),
        'request_sha256':sha(a.request),'state_once':a.state_once,'D3_FAST':'0','D3_FUSED':'0',
        'torch':torch.__version__,'transformers':transformers.__version__,'torch_hip':torch.version.hip,
        'kernel_bindings':kernels,'result':result}
    a.output.write_text(json.dumps(output,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({'output':str(a.output),'sha256':sha(a.output),'gpu_used':True,'development_reference_only':True}))

if __name__=='__main__':main()
