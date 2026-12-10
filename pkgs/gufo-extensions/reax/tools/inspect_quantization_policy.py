#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Inspect/plan REAX GGUF precision using Gufo's parser; no quantization math.

Run on compute with the existing Python closure. Snapshot uses mmap and reads
headers, tokenizer metadata, and small protected tensors only. It never loads
a model or touches a GPU. Candidate checks compare against the retained 16-bit
reference: same architecture, tokenizer, names/shapes, and unchanged F32 head.
This does not qualify numerical accuracy or relax any serving runtime guard.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import math
import mmap
from pathlib import Path
import struct
import sys

SCHEMA='reax-quantization-policy-v1'
COMPONENTS={'d3u':('qwen35',5120),'utopia':('gemma4',5376),'karpo':('gemma4',5376)}
RELEASE='5fe7ccea482bc7d63c65296eae1df5763ce04564'
SOURCES={'d3u':'3ac9ff15579ca9193a0d44f4fa9056f2ea62731d',
    'utopia':'ee021e6472e50e85412aa49f0a4f393f0533a470','karpo':'2ab6b034047b35834d8e8b586479062a72b5e9a1'}
READOUT_SHA256={'d3u':'a60b7a43b4d5698c426338695daf1ce02d6e8c536ce56a980664330246ee88d7',
    'utopia':'ccb630d849aed395b9a61cf72cd375cf6f91ccd133998df691cc7185aa82b90a',
    'karpo':'ccb630d849aed395b9a61cf72cd375cf6f91ccd133998df691cc7185aa82b90a'}
# Only quantization bookkeeping may change; all tokenizer bytes and semantic
# REAX/model metadata must remain identical. Precision provenance is sidecar data.
MUTABLE_METADATA={'general.file_type','general.quantization_version'}
PROJECTION_SUFFIXES={'ffn_gate.weight','ffn_up.weight','ffn_down.weight',
    'attn_q.weight','attn_k.weight','attn_v.weight','attn_output.weight',
    'attn_qkv.weight','attn_gate.weight'}
D3_EXTRA_PROTECTED={'ssm_alpha.weight','ssm_beta.weight','ssm_out.weight'}

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def sha_window(data,start,size):
    """Bound the allocation even for multi-GB protected embeddings."""
    h=hashlib.sha256();chunk=4*1024*1024
    for offset in range(0,size,chunk):h.update(data[start+offset:start+min(offset+chunk,size)])
    return h.hexdigest()

def suffix(name):
    return name.split('.',2)[2] if name.startswith('blk.') else name

def expected_type(name,tensor,component,policy):
    """Explicit candidate policy, not a reconstruction of quantizer heuristics."""
    if policy=='reference':return tensor['type_name']
    if name=='reax.readout.weight':return 'F32'
    if name=='token_embd.weight':return 'BF16'
    if component=='d3u' and suffix(name) in D3_EXTRA_PROTECTED:return 'BF16'
    if name.startswith('blk.') and suffix(name) in PROJECTION_SUFFIXES:
        return 'Q8_0'
    # Norms, RoPE, layer scales, convolution, A/dt and other source tensors keep
    # their exact type. No glob quantizes unknown/small matrices accidentally.
    return tensor['type_name']

def protected(name,tensor,component):
    return expected_type(name,tensor,component,'q8-conservative')!='Q8_0'

def validate_identity(snapshot,component):
    architecture,width=COMPONENTS[component]
    metadata=snapshot['metadata'];ts=snapshot['tensors']
    if metadata.get('general.architecture')!=architecture:raise ValueError('wrong component architecture')
    for key,value in {'reax.release_revision':RELEASE,'reax.source_revision':SOURCES[component],
        architecture+'.embedding_length':width,architecture+'.block_count':64 if component=='d3u' else 60,
        'reax.layer_executions':64 if component=='d3u' else 60}.items():
        if metadata.get(key)!=value:raise ValueError('not the pinned component contract: '+key)
    if component=='d3u':
        if metadata.get('reax.checkpoint')!='d3-ultra':raise ValueError('not the D3 component')
    elif metadata.get('reax.part')!=component:raise ValueError('wrong Gemma component')
    head=ts.get('reax.readout.weight')
    if not head or head['type_name']!='F32' or head['shape']!=[255,width]:
        raise ValueError('decision head must be F32 with the exact 255-way geometry')
    if not head.get('payload_sha256'):raise ValueError('decision head payload was not hashed')

def snapshot(path,parser_path,component,hash_limit=16*1024*1024,hash_all_protected=False):
    spec=importlib.util.spec_from_file_location('gufo_quantization_gguf',parser_path)
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    state=g.parse_gguf(path)
    metadata={**state['metadata'],**state['user_kv']}
    tensors={};type_bytes=Counter();type_counts=Counter();protected_bytes=0;regions=[]
    with path.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as data:
        # Gufo's public parser skips large tokenizer arrays. Reuse its Reader
        # to hash their native encoded records, including IDs/order/value types.
        r=g.Reader(data);r.pos=4
        version=r.u32();count=r.u64();kvcount=r.u64();tokenizer={}
        for _ in range(kvcount):
            start=r.pos;key=r.string();tag=r.u32();r.skip_value(tag)
            if key.startswith('tokenizer.'):
                tokenizer[key]=hashlib.sha256(data[start:r.pos]).hexdigest()
        if version!=state['version'] or count!=state['n_tensors']:raise ValueError('parser header mismatch')
        for source in state['tensors']:
            name=source['name']
            if name in tensors:raise ValueError('duplicate tensor name: '+name)
            block=g.GGML_TYPE_BLOCK.get(source['type'])
            if block is None:raise ValueError('unknown tensor byte layout: '+source['type_name'])
            elements=math.prod(source['shape']);bs,encoded=block
            if elements%bs or source['shape'][-1]%bs:raise ValueError('partial quantization block row: '+name)
            size=elements//bs*encoded;start=state['data_offset']+source['offset']
            if start<state['data_offset'] or start+size>state['file_size']:
                raise ValueError('tensor outside file: '+name)
            regions.append((start,start+size,name))
            tensor={'shape':source['shape'],'type_name':source['type_name'],
                    'elements':elements,'payload_bytes':size}
            if protected(name,tensor,component):
                protected_bytes+=size
                if hash_all_protected or size<=hash_limit or name=='reax.readout.weight':
                    tensor['payload_sha256']=sha_window(data,start,size)
            tensors[name]=tensor;type_bytes[source['type_name']]+=size;type_counts[source['type_name']]+=1
        regions.sort()
        for before,after in zip(regions,regions[1:]):
            if before[1]>after[0]:raise ValueError('overlapping tensor payloads: '+before[2]+' / '+after[2])
    result={'schema':SCHEMA,'kind':'snapshot','path':str(path),'file_bytes':state['file_size'],
        'component':component,'parser_sha256':sha(parser_path),'metadata':metadata,
        'tokenizer_encoded_record_sha256':tokenizer,'tensors':tensors,'gpu_used':False,
        'summary':{'tensor_count':len(tensors),'tensor_payload_bytes':sum(type_bytes.values()),
            'type_payload_bytes':dict(type_bytes),'type_tensor_counts':dict(type_counts),
            'protected_payload_bytes':protected_bytes,'small_protected_hash_limit':hash_limit,
            'protected_hash_scope':'all-protected-streamed' if hash_all_protected else 'protected-up-to-16MiB-plus-readout',
            'protected_tensor_count':sum(protected(n,t,component) for n,t in tensors.items()),
            'protected_payloads_hashed':sum('payload_sha256' in t for t in tensors.values()),
            'protected_payload_bytes_hashed':sum(t['payload_bytes'] for t in tensors.values() if 'payload_sha256' in t),
            'large_protected_payloads_not_hashed':[n for n,t in tensors.items() if protected(n,t,component) and 'payload_sha256' not in t]}}
    validate_identity(result,component)
    return result

def plan(reference,component,policy):
    validate_identity(reference,component)
    changed=[];bytype=Counter();counts=Counter();source_bytes=0;target_bytes=0
    # Block layout sizes from the native GGML formats, not quantization math.
    sizes={'F32':(1,4),'BF16':(1,2),'F16':(1,2),'Q8_0':(32,34)}
    for name,t in reference['tensors'].items():
        source_bytes+=t['payload_bytes'];want=expected_type(name,t,component,policy)
        if want not in sizes:raise ValueError('planning requires a 16-bit source reference')
        block,encoded=sizes[want]
        if t['elements']%block or t['shape'][-1]%block:raise ValueError('requested type cannot represent tensor rows: '+name)
        size=t['elements']//block*encoded;target_bytes+=size;bytype[want]+=size;counts[want]+=1
        if want!=t['type_name']:changed.append({'name':name,'source_type':t['type_name'],'target_type':want,
            'source_bytes':t['payload_bytes'],'target_bytes':size})
    overrides=['^reax\\.readout\\.weight$=f32']
    if component=='d3u':overrides+=['ssm_alpha\\.weight$=bf16','ssm_beta\\.weight$=bf16','ssm_out\\.weight$=bf16','ssm_conv1d\\.weight$=f32']
    return {'schema':SCHEMA,'kind':'plan','component':component,'policy':policy,'qualified':False,
        'reference_path':reference['path'],'reference_file_bytes':reference['file_bytes'],
        'source_payload_bytes':source_bytes,'estimated_target_payload_bytes':target_bytes,
        'estimated_target_file_bytes_excluding_new_metadata_and_padding':reference['file_bytes']-source_bytes+target_bytes,
        'target_type_payload_bytes':dict(bytype),'target_type_tensor_counts':dict(counts),
        'changed_tensors':changed,'protected_small_payload_checks':sum('payload_sha256' in t for t in reference['tensors'].values()),
        'quantizer_options_argv':['--token-embedding-type','bf16',*[v for o in overrides for v in ['--tensor-type',o]]],
        'limits':['Header/type policy only; no accuracy or runtime qualification.',
            '16-bit native references already differ from released FP8/W4A4 arithmetic.',
            'Keep released sources/16-bit references; never substitute a re-quantized candidate as the reference.']}

def compare(reference,candidate,component,policy):
    validate_identity(reference,component);validate_identity(candidate,component)
    errors=[];notes=[]
    if policy=='q8-conservative' and candidate['metadata'].get('general.file_type')!=7:
        errors.append('candidate general.file_type must declare MOSTLY_Q8_0 (7)')
    if set(reference['tensors'])!=set(candidate['tensors']):errors.append('tensor name set changed')
    rm={k:v for k,v in reference['metadata'].items() if k not in MUTABLE_METADATA}
    cm={k:v for k,v in candidate['metadata'].items() if k not in MUTABLE_METADATA}
    for key in sorted(set(rm)|set(cm)):
        if rm.get(key)!=cm.get(key):errors.append('semantic metadata changed: '+key)
    if reference['tokenizer_encoded_record_sha256']!=candidate['tokenizer_encoded_record_sha256']:
        errors.append('tokenizer metadata bytes changed')
    preserved=0;changed=0
    for name,t in reference['tensors'].items():
        other=candidate['tensors'].get(name)
        if other is None:continue
        if t['shape']!=other['shape']:errors.append('tensor geometry changed: '+name)
        want=expected_type(name,t,component,policy)
        if other['type_name']!=want:errors.append(f'tensor type {name}: expected {want}, got {other["type_name"]}')
        if want!=t['type_name']:changed+=1
        elif 'payload_sha256' in t:
            if t['payload_sha256']!=other.get('payload_sha256'):errors.append('protected tensor bytes changed: '+name)
            else:preserved+=1
    if reference['metadata'].get('reax.precision'):
        notes.append('Preserved reax.precision describes source lineage; actual candidate tensor types and this receipt define new precision.')
    return {'schema':SCHEMA,'kind':'candidate-check','component':component,'policy':policy,
        'qualified':False,'artifact_policy_passed':not errors,'errors':errors,'notes':notes,
        'unchanged_protected_payloads_compared':preserved,
        'protected_hash_scope':reference['summary'].get('protected_hash_scope','protected-up-to-16MiB-plus-readout'),
        'requantized_tensor_count':changed,
        'reference_path':reference['path'],'candidate_path':candidate['path'],
        'semantic_metadata_entries_compared':len(rm),
        'quantization_bookkeeping_metadata_changes':{key:{'reference':reference['metadata'].get(key),
            'candidate':candidate['metadata'].get(key)} for key in MUTABLE_METADATA
            if reference['metadata'].get(key)!=candidate['metadata'].get(key)},
        'tokenizer_encoded_records_compared':len(reference['tokenizer_encoded_record_sha256']),
        'readout_raw_payload_sha256':{'reference':reference['tensors']['reax.readout.weight']['payload_sha256'],
            'candidate':candidate['tensors']['reax.readout.weight']['payload_sha256']},
        'reference_summary':reference['summary'],'candidate_summary':candidate['summary'],
        'runtime_and_quality_qualified':False,'gpu_used':False}

def readout_proof(reference,candidate,path,component):
    """Hash raw F32 bytes against the exact released head, without tensor math."""
    file_sha=sha(path)
    if file_sha!=READOUT_SHA256[component]:raise ValueError('readout source is not the pinned released head')
    with path.open('rb') as f:
        size=struct.unpack('<Q',f.read(8))[0];header=json.loads(f.read(size))
        names=set(header)-{'__metadata__'}
        if names!={'weight'}:raise ValueError('unexpected head tensors')
        head=header['weight']
        if head['dtype']!='F32' or head['shape']!=[255,COMPONENTS[component][1]]:raise ValueError('head source geometry/dtype')
        start,stop=head['data_offsets'];f.seek(8+size+start);raw=f.read(stop-start)
    digest=hashlib.sha256(raw).hexdigest()
    if len(raw)!=stop-start:raise ValueError('truncated head payload')
    for snapshot_ in [reference,candidate] if candidate else [reference]:
        if snapshot_['tensors']['reax.readout.weight']['payload_sha256']!=digest:
            raise ValueError('GGUF head payload differs from the released F32 head')
    return {'source':str(path),'pinned_source_file_sha256':file_sha,'payload_bytes':len(raw),
        'shape':head['shape'],'dtype':'F32','raw_payload_sha256':digest,
        'reference_matches_source':True,'candidate_matches_source':True if candidate else None,
        'method':'Gufo parser raw GGUF bytes versus safetensors raw F32 bytes; no numerical conversion'}

def read_snapshot(path):
    result=json.loads(path.read_text())
    if result.get('schema')!=SCHEMA or result.get('kind')!='snapshot':raise ValueError('not a policy snapshot')
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--component',choices=COMPONENTS,required=True)
    p.add_argument('--policy',choices=['q8-conservative','reference'],default='q8-conservative')
    p.add_argument('--gufo-parser',type=Path)
    src=p.add_mutually_exclusive_group(required=True);src.add_argument('--reference',type=Path);src.add_argument('--reference-snapshot',type=Path)
    dst=p.add_mutually_exclusive_group();dst.add_argument('--candidate',type=Path);dst.add_argument('--candidate-snapshot',type=Path)
    p.add_argument('--snapshot-output',type=Path)
    p.add_argument('--readout-source',type=Path,help='verify raw head bytes directly against pinned Library safetensors')
    p.add_argument('--hash-all-protected',action='store_true',help='stream every protected payload through SHA256 in bounded 4MiB chunks')
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    if (a.reference or a.candidate) and not a.gufo_parser:p.error('GGUF inspection requires --gufo-parser')
    reference=snapshot(a.reference,a.gufo_parser,a.component,hash_all_protected=a.hash_all_protected) if a.reference else read_snapshot(a.reference_snapshot)
    if a.hash_all_protected and reference['summary'].get('protected_hash_scope')!='all-protected-streamed':
        p.error('--hash-all-protected needs a freshly read reference or an all-protected reference snapshot')
    if a.snapshot_output:a.snapshot_output.write_text(json.dumps(reference,indent=2)+'\n')
    candidate=snapshot(a.candidate,a.gufo_parser,a.component,hash_all_protected=a.hash_all_protected) if a.candidate else read_snapshot(a.candidate_snapshot) if a.candidate_snapshot else None
    result=compare(reference,candidate,a.component,a.policy) if candidate else plan(reference,a.component,a.policy)
    if a.readout_source:result['released_head_raw_byte_proof']=readout_proof(reference,candidate,a.readout_source,a.component)
    result['inspector_sha256']=sha(Path(__file__))
    rendered=json.dumps(result,indent=2)+'\n'
    if a.output:a.output.write_text(rendered)
    else:sys.stdout.write(rendered)
    if candidate and not result['artifact_policy_passed']:raise SystemExit(1)

if __name__=='__main__':main()
