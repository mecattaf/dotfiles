#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tiny CPU numerical fixtures from pinned upstream implementations, never model weights.

Uses the released REAX source and an exact Transformers 5.17.0 source overlay.
Run on compute through runtime-test; every tensor is explicitly on CPU and GPU
visibility must already be empty. This is diagnostic development code, no server.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import importlib.metadata
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

REAX_REVISION = '2cccfee650459a3f49fdf33cef1080ac12ac55f6'
RELEASE_REVISION = '5fe7ccea482bc7d63c65296eae1df5763ce04564'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module
    spec.loader.exec_module(module);return module

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--release',type=Path,required=True)
    p.add_argument('--transformers-source',type=Path,required=True)
    p.add_argument('--source-manifest',type=Path,default=Path(__file__).with_name('reference-sources.json'))
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if __import__('socket').gethostname()!='strix-coordinator':
        p.error('Run numerical probes on strix-coordinator')
    for key in ('HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','CUDA_VISIBLE_DEVICES'):
        if os.environ.get(key)!='':p.error(f'{key} must be explicitly empty')
    pins=json.loads(a.source_manifest.read_text())
    if pins['reax_engine_revision']!=REAX_REVISION or pins['release_revision']!=RELEASE_REVISION:
        p.error('source manifest revision differs from this probe')
    for root,files in ((a.release,pins['release_files']),(a.transformers_source,pins['transformers_files'])):
        for relative,expected in files.items():
            path=root/relative
            if sha(path)!=expected:raise ValueError(f'pinned source mismatch: {path}')
    sys.path.insert(0,str(a.transformers_source.resolve()))
    sys.path.insert(0,str(a.release/'engine'))
    sys.path.insert(0,str(a.release/'part-d3u'))
    import torch
    import torch.nn.functional as F
    import transformers
    from transformers.models.qwen3_5 import modeling_qwen3_5 as qwen
    from transformers.models.gemma4 import modeling_gemma4 as gemma
    from engine.backends.karpo_gemma import KarpoGemmaBackend
    from engine import pplx_engine as pe
    import d3_runtime as d3
    if transformers.__version__!='5.17.0':raise RuntimeError('Reference source must be Transformers 5.17.0')
    torch.set_num_threads(2);torch.manual_seed(20261210)
    cases={};checks=[];binary={}
    def raw(x):return {'shape':list(x.shape),'dtype':str(x.dtype),'values':x.detach().cpu().float().tolist()}
    def tensor(name,x,origin='synthetic_input'):
        value=x.detach().cpu().contiguous().clone()
        binary[name]=value
        return {'tensor':name,'shape':list(value.shape),'dtype':str(value.dtype),'origin':origin}
    def diff(x,y):return float((x.float()-y.float()).abs().max())
    def check(name,x,y,tolerance):
        error=diff(x,y);checks.append({'name':name,'max_abs_error':error,'tolerance':tolerance,'passed':error<=tolerance})
        if error>tolerance:raise AssertionError(checks[-1])
    def rnd(*shape,dtype=torch.float32,scale=.35):return (torch.randn(*shape,device='cpu')*scale).to(dtype)

    # Actual source functions and source module, distinct implementations.
    x=rnd(3,8,dtype=torch.bfloat16);w=rnd(8,dtype=torch.bfloat16,scale=.1);gate=rnd(3,8,dtype=torch.bfloat16)
    qn=qwen.Qwen3_5RMSNorm(8).to(torch.bfloat16);qn.weight.data.copy_(w)
    qg=qwen.Qwen3_5RMSNormGated(8).to(torch.bfloat16);qg.weight.data.copy_(w+1)
    gn=gemma.Gemma4RMSNorm(8).to(torch.bfloat16);gn.weight.data.copy_(w+1)
    with torch.inference_mode():
        qref=qn(x);pref=pe.rms_norm(x,w,1e-6)
        check('qwen_source_rms_vs_reax_rms',qref,pref,0)
        gated=qg(x,gate);pgated=pe.rms_norm_gated(x,gate,w+1,1e-6)
        check('qwen_source_gated_rms_vs_reax_gated',gated,pgated,0)
        gref=gn(x)
    cases['normalization']={'x':raw(x),'qwen_zero_centered_weight':raw(w),'converted_weight':raw(w+1),'gate':raw(gate),
                            'qwen_rms':raw(qref),'qwen_gated_rms':raw(gated),'gemma_rms':raw(gref),'epsilon':1e-6}
    # Projection records the real BF16 reference and separately labels a CPU
    # FP16 arithmetic candidate; no assertion that FP16 reproduces BF16.
    proj=rnd(9,8,dtype=torch.bfloat16)
    with torch.inference_mode():
        expected=pe.Linear(proj,'bf16')(x)
        half=F.linear(x.to(torch.float16),proj.to(torch.float16)).float()
    cases['projection']={'x':raw(x),'weight':raw(proj),'bf16_reference':raw(expected),'fp16_candidate':raw(half),
                         'candidate_max_abs_error':diff(expected,half)}
    positions=torch.tensor([0,1,7,31],device='cpu');rot=2
    inv=1.0/(1e7**(torch.arange(0,rot,2,dtype=torch.float32)/rot))
    phase=torch.outer(positions.float(),inv);phase=torch.cat([phase,phase],-1)
    cos,sin=phase.cos().to(torch.bfloat16),phase.sin().to(torch.bfloat16)
    rx=rnd(4,2,8,dtype=torch.bfloat16);rw=rnd(8,dtype=torch.bfloat16,scale=.05)
    with torch.inference_mode():rout=pe.norm_rope(rx,rw,cos[:,None],sin[:,None],1e-6,rot)
    cases['qwen_norm_rope']={'x':raw(rx),'zero_centered_weight':raw(rw),'positions':positions.tolist(),
                             'cos':raw(cos),'sin':raw(sin),'rotary_columns':rot,'theta':1e7,'output':raw(rout)}

    # Both functions are the exact pinned Transformers implementation, one
    # recurrent and one chunked. Prefix continuation must retain F32 state.
    for dtype in (torch.float32,torch.bfloat16):
        suffix=str(dtype).split('.')[-1]
        query=rnd(1,9,2,4,dtype=dtype).repeat_interleave(2,dim=2);key=rnd(1,9,2,4,dtype=dtype).repeat_interleave(2,dim=2);value=rnd(1,9,4,4,dtype=dtype)
        decay=-torch.rand(1,9,4,device='cpu')*.25;beta=torch.rand(1,9,4,device='cpu').to(dtype)
        kw=dict(g=decay,beta=beta,output_final_state=True,use_qk_l2norm_in_kernel=True)
        with torch.inference_mode():
            chunk,st=qwen.torch_chunk_gated_delta_rule(query,key,value,**kw)
            recurrent,rst=qwen.torch_recurrent_gated_delta_rule(query,key,value,**kw)
            first,pst=qwen.torch_chunk_gated_delta_rule(query[:,:4],key[:,:4],value[:,:4],
                g=decay[:,:4],beta=beta[:,:4],output_final_state=True,use_qk_l2norm_in_kernel=True)
            rest,final=qwen.torch_chunk_gated_delta_rule(query[:,4:],key[:,4:],value[:,4:],
                g=decay[:,4:],beta=beta[:,4:],initial_state=pst,output_final_state=True,use_qk_l2norm_in_kernel=True)
        # Same computation, independent scan/chunk summation ordering.
        tol=1e-6 if dtype==torch.float32 else .002
        check('delta_chunk_vs_recurrent_'+suffix,chunk,recurrent,tol)
        check('delta_split_prefix_output_'+suffix,chunk,torch.cat([first,rest],1),tol)
        check('delta_split_final_state_'+suffix,st,final,1e-6)
        cases['delta_'+suffix]={'query':raw(query),'key':raw(key),'value':raw(value),'decay_log':raw(decay),'beta':raw(beta),
            'chunk_output':raw(chunk),'recurrent_output':raw(recurrent),'prefix_state':raw(pst),'final_state':raw(st),
            'prefix_length':4,'qk_l2_normalization':True,'query_scale':.5,'grouped_key_heads':2,'value_heads':4,'qk_repeat_interleave':2}

    # The source causal-convolution function, compared whole vs prefix+tail.
    mixed=rnd(1,6,9,dtype=torch.bfloat16);convw=rnd(6,4,dtype=torch.bfloat16)
    with torch.inference_mode():
        whole=qwen.causal_conv1d_fn(mixed,convw,None,activation='silu')
        prefix=qwen.causal_conv1d_fn(mixed[:,:,:4],convw,None,activation='silu')
        extended=qwen.causal_conv1d_fn(torch.cat([mixed[:,:,1:4],mixed[:,:,4:]],-1),convw,None,activation='silu')[:,:,3:]
    check('causal_convolution_prefix_continuation',whole,torch.cat([prefix,extended],-1),0)
    cases['causal_conv']={'x':raw(mixed),'weight':raw(convw),'activation':'silu','prefix_length':4,'output':raw(whole)}

    # Actual D3 two-call SDPA function vs one explicit prefix-block mask.
    q=rnd(2,4,8,4);k=rnd(2,2,8,4);v=rnd(2,2,8,4)
    blocks=d3.StateBlocks.of(8,[8,6],[3,2])
    with torch.inference_mode():
        actual,_=d3.block_attention(None,q,k,v,blocks,scaling=.5)
        expected=torch.zeros_like(q)
        for row,(first,end) in enumerate(blocks.bounds):
            mask=torch.zeros(8,8,dtype=torch.bool,device='cpu')
            mask[first:end,first:end]=True;mask[end:,first:]=True
            mask[:first,:first]=torch.eye(first,dtype=torch.bool)
            y=F.scaled_dot_product_attention(q[row:row+1],k[row:row+1].repeat_interleave(2,1),v[row:row+1].repeat_interleave(2,1),attn_mask=mask,scale=.5)
            expected[row,:,first:]=y[0,:,first:]
    check('d3_two_sdpa_vs_dense_prefix_mask',actual.transpose(1,2),expected,2e-7)
    cases['d3_prefix_attention']={'query':raw(q),'key':raw(k),'value':raw(v),'bounds':blocks.bounds,'scale':.5,'output':raw(actual)}

    # Actual released Karpo mask + readout methods, no model construction.
    backend=object.__new__(KarpoGemmaBackend);backend.device=torch.device('cpu');backend.dtype=torch.float32
    backend.window=4;backend.cfg={'attention':'bidirectional','temperatures':{'choice':1,'noul':1,'score':1}}
    seq=SimpleNamespace(length=9,positions=[0,1,2,3,4,5,3,4,5],segments=[0,0,0,1,1,1,2,2,2])
    masks,pos=backend.masks([seq],9)
    q=rnd(1,4,9,4);k=rnd(1,2,9,4);v=rnd(1,2,9,4)
    attn={}
    with torch.inference_mode():
        for kind,mask in masks.items():
            # Gemma's normalized Q/K attention uses scale=1, not D^-0.5.
            result=F.scaled_dot_product_attention(q,k.repeat_interleave(2,1),v.repeat_interleave(2,1),attn_mask=mask,scale=1.0)
            virtual=torch.zeros_like(result)
            for seg in (0,1,2):
                rows=[i for i,s in enumerate(seq.segments) if s==seg]
                keys=[i for i,s in enumerate(seq.segments) if s in (0,seg)]
                ownmask=mask[0,0][rows][:,keys]
                y=F.scaled_dot_product_attention(q[:,:,rows],k[:,:,keys].repeat_interleave(2,1),v[:,:,keys].repeat_interleave(2,1),attn_mask=ownmask,scale=1.0)
                virtual[:,:,rows]=y
            check('gemma_virtual_vs_source_mask_'+kind,result,virtual,2e-7)
            attn[kind]={'mask':raw(mask),'output':raw(result)}
    backend.readout=rnd(255,32,scale=.2);backend.cap=30
    hidden=rnd(2,32,dtype=torch.bfloat16)
    with torch.inference_mode():
        logits=backend.read(hidden);probs=backend._softmax(logits[0,:7],'choice')
    cases['gemma_attention']={'query':raw(q),'key':raw(k),'value':raw(v),'positions':pos.tolist(),
        'segments':seq.segments,'sliding_window':4,'scale':1.0,'types':attn}
    cases['gemma_head']={'hidden':raw(hidden),'weight':raw(backend.readout),'softcap':30,'logits':raw(logits),
                         'choice_options':7,'choice_probabilities':probs}

    # Full released GDN head geometry, short T, using the exact 5.17 source.
    # The source primitive expects Q/K heads already repeated to the V heads;
    # the actual shipped D3 StateOnce does this before its call too.
    query=rnd(1,5,16,128,dtype=torch.bfloat16);key=rnd(1,5,16,128,dtype=torch.bfloat16)
    value=rnd(1,5,48,128,dtype=torch.bfloat16)
    decay=-torch.rand(1,5,48,device='cpu')*.25;beta=torch.rand(1,5,48,device='cpu').to(torch.bfloat16)
    expanded_q=query.repeat_interleave(3,dim=2);expanded_k=key.repeat_interleave(3,dim=2)
    with torch.inference_mode():
        whole,whole_state=qwen.torch_chunk_gated_delta_rule(expanded_q,expanded_k,value,g=decay,beta=beta,
            output_final_state=True,use_qk_l2norm_in_kernel=True)
        recurrent,recurrent_state=qwen.torch_recurrent_gated_delta_rule(expanded_q,expanded_k,value,g=decay,beta=beta,
            output_final_state=True,use_qk_l2norm_in_kernel=True)
        prefix,prefix_state=qwen.torch_chunk_gated_delta_rule(expanded_q[:,:2],expanded_k[:,:2],value[:,:2],
            g=decay[:,:2],beta=beta[:,:2],output_final_state=True,use_qk_l2norm_in_kernel=True)
        suffix,split_state=qwen.torch_chunk_gated_delta_rule(expanded_q[:,2:],expanded_k[:,2:],value[:,2:],
            g=decay[:,2:],beta=beta[:,2:],initial_state=prefix_state,output_final_state=True,use_qk_l2norm_in_kernel=True)
    check('d3_released_geometry_chunk_vs_recurrent',whole,recurrent,.002)
    check('d3_released_geometry_split_output',whole,torch.cat([prefix,suffix],1),.002)
    check('d3_released_geometry_split_state',whole_state,split_state,1e-6)
    check('d3_released_geometry_recurrent_state',whole_state,recurrent_state,1e-6)
    cases['released_d3_delta']={'layout':'B,T,H,D','grouped_key_heads':16,'value_heads':48,'head_dim':128,
        'qk_repeat_interleave':3,'prefix_length':2,'qk_l2_normalization':True,'query_scale':128**-.5,
        'query':tensor('d3_delta.query',query),'key':tensor('d3_delta.key',key),'value':tensor('d3_delta.value',value),
        'decay_log':tensor('d3_delta.decay_log',decay),'beta':tensor('d3_delta.beta',beta),
        'output':tensor('d3_delta.output',whole,'generated_reference_output'),
        'prefix_state':tensor('d3_delta.prefix_state',prefix_state,'generated_reference_state'),
        'final_state':tensor('d3_delta.final_state',whole_state,'generated_reference_state'),
        'state_layout':'B,value_heads,key_dim,value_dim','state_dtype':'torch.float32'}

    # Both released Gemma attention geometries, including actual-source norms
    # and RoPE using the released config. No huge model is constructed.
    fixed_seq=SimpleNamespace(length=5,positions=[0,1,2,3,2],segments=[0,0,1,1,2])
    backend.dtype=torch.bfloat16;backend.window=1024
    fixed_masks,fixed_pos=backend.masks([fixed_seq],5)
    released_gemma_config=gemma.Gemma4TextConfig.from_dict(json.loads((a.release/'part-karpo/config.json').read_text())['text_config'])
    released_rotary=gemma.Gemma4TextRotaryEmbedding(released_gemma_config)
    for kind,heads,dim in [('sliding_attention',16,256),('full_attention',4,512)]:
        projected_q=rnd(1,32,5,dim,dtype=torch.bfloat16);projected_k=rnd(1,heads,5,dim,dtype=torch.bfloat16)
        projected_v=rnd(1,heads,5,dim,dtype=torch.bfloat16) if kind=='sliding_attention' else projected_k
        qnorm=gemma.Gemma4RMSNorm(dim).to(torch.bfloat16);knorm=gemma.Gemma4RMSNorm(dim).to(torch.bfloat16)
        qnorm.weight.data.copy_(1+rnd(dim,dtype=torch.bfloat16,scale=.1))
        knorm.weight.data.copy_(1+rnd(dim,dtype=torch.bfloat16,scale=.1))
        vnorm=gemma.Gemma4RMSNorm(dim,with_scale=False)
        mask=fixed_masks[kind];repeat=32//heads
        with torch.inference_mode():
            cos,sin=released_rotary(projected_q,fixed_pos,kind)
            q_before_rope=qnorm(projected_q);k_before_rope=knorm(projected_k)
            q=gemma.apply_rotary_pos_emb(q_before_rope,cos,sin)
            k=gemma.apply_rotary_pos_emb(k_before_rope,cos,sin)
            v=vnorm(projected_v)
            actual=F.scaled_dot_product_attention(q,k.repeat_interleave(repeat,1),v.repeat_interleave(repeat,1),attn_mask=mask,scale=1.0)
            virtual=torch.zeros_like(actual)
            for segment in (0,1,2):
                rows=[i for i,s in enumerate(fixed_seq.segments) if s==segment]
                keys=[i for i,s in enumerate(fixed_seq.segments) if s in (0,segment)]
                y=F.scaled_dot_product_attention(q[:,:,rows],k[:,:,keys].repeat_interleave(repeat,1),
                    v[:,:,keys].repeat_interleave(repeat,1),attn_mask=mask[0,0][rows][:,keys],scale=1.0)
                virtual[:,:,rows]=y
        check('gemma_released_geometry_virtual_'+kind,actual,virtual,.002)
        stem='gemma_'+kind
        cases['released_'+stem]={'layout':'B,H,T,D','query_heads':32,'key_value_heads':heads,'head_dim':dim,
            'positions':fixed_pos.tolist(),'segments':fixed_seq.segments,'sliding_window':1024,'scale':1.0,
            'projected_query':tensor(stem+'.projected_query',projected_q),'projected_key':tensor(stem+'.projected_key',projected_k),
            'projected_value':tensor(stem+'.projected_value',projected_v),
            'query_norm_weight':tensor(stem+'.query_norm_weight',qnorm.weight,'synthetic_weight'),
            'key_norm_weight':tensor(stem+'.key_norm_weight',knorm.weight,'synthetic_weight'),
            'query_before_rope':tensor(stem+'.query_before_rope',q_before_rope,'generated_reference_output'),
            'key_before_rope':tensor(stem+'.key_before_rope',k_before_rope,'generated_reference_output'),
            'cos':tensor(stem+'.cos',cos,'generated_reference_output'),'sin':tensor(stem+'.sin',sin,'generated_reference_output'),
            'query':tensor(stem+'.query',q,'generated_reference_output'),
            'key':tensor(stem+'.key',k,'generated_reference_output'),'value':tensor(stem+'.value',v,'generated_reference_output'),
            'mask':tensor(stem+'.mask',mask),'output':tensor(stem+'.output',actual,'generated_reference_output'),
            'epsilon':1e-6,'global_k_eq_v_before_norm':kind=='full_attention',
            'rope_parameters':released_gemma_config.rope_parameters[kind],
            'boundary':'synthetic projection outputs through actual source normalization, RoPE, and attention'}

    # Real byte-pinned trained decision heads, with synthetic BF16 hidden rows.
    # Only the small head files are loaded; no trained backbone is instantiated.
    from safetensors.torch import load_file,save_file
    for part,width,cap in [('part-karpo',5376,30.0),('part-d3u',5120,None)]:
        path=a.release/part/'readout.safetensors'
        head=load_file(str(path),device='cpu')['weight']
        if head.dtype!=torch.float32 or tuple(head.shape)!=(255,width):raise ValueError('wrong trained head')
        hidden=rnd(2,width,dtype=torch.bfloat16,scale=.12)
        backend.readout=head;backend.cap=cap
        with torch.inference_mode():
            pre_cap=hidden.float() @ head.T
            if part=='part-d3u':
                # Call the shipped Pplx readout, preserving its FP32 branch.
                logits=pe.PplxEngine._readout(SimpleNamespace(full_head=None,readout=head),hidden)
            else:logits=backend.read(hidden)
            probabilities=(logits[:,:7]/(1.046 if part=='part-d3u' else 1.0)).softmax(-1)
        stem=part.replace('-','_')+'_head'
        cases['trained_head_'+part]={'source':str(path),'sha256':sha(path),'shape':list(head.shape),
            'weight_origin':'actual_trained_head_from_release_not_copied_into_fixture',
            'hidden':tensor(stem+'.hidden',hidden),
            'pre_softcap_logits':tensor(stem+'.pre_softcap',pre_cap,'actual_trained_head_derived_output'),
            'logits':tensor(stem+'.logits',logits,'actual_trained_head_derived_output'),'softcap':cap,'option_count':7,
            'temperature':1.046 if part=='part-d3u' else 1.0,
            'probabilities':tensor(stem+'.probabilities',probabilities,'actual_trained_head_derived_output'),
            'sample_first_seven_pre_softcap':pre_cap[:,:7].tolist(),'sample_first_seven_logits':logits[:,:7].tolist(),
            'sample_probabilities':probabilities.tolist()}
        checks.append({'name':'real_trained_fp32_head_'+part,'passed':bool(torch.isfinite(logits).all())})

    # A complete tiny official stack validates the source API/reference mode,
    # not REAX checkpoint quality. K=V and alternating local/global geometry.
    config=gemma.Gemma4TextConfig(vocab_size=64,hidden_size=32,intermediate_size=64,
        num_hidden_layers=2,num_attention_heads=4,num_key_value_heads=2,head_dim=8,
        global_head_dim=16,num_global_key_value_heads=1,sliding_window=4,
        layer_types=['sliding_attention','full_attention'],hidden_size_per_layer_input=0,
        vocab_size_per_layer_input=64,attention_k_eq_v=True,final_logit_softcapping=30.0)
    config._attn_implementation='sdpa'
    model=gemma.Gemma4TextModel(config).eval()
    with torch.inference_mode():
        stack=model(input_ids=torch.tensor([[1,2,3,4,5,6,7,8,9]]),position_ids=pos,
                    attention_mask=masks,use_cache=False).last_hidden_state
    cases['tiny_gemma_stack']={'config':config.to_dict(),'input_ids':[[1,2,3,4,5,6,7,8,9]],'output':raw(stack),
                              'parameters':sum(p.numel() for p in model.parameters())}
    checks.append({'name':'tiny_official_gemma_stack_explicit_masks','passed':bool(torch.isfinite(stack).all())})
    # Complete tiny D3-shaped hybrid stacks through the actual shipped runtime:
    # per-question PromptEncoder versus state-once cache continuation.
    for dtype in (torch.float32,torch.bfloat16):
        dtype_name=str(dtype).split('.')[-1]
        cfg=qwen.Qwen3_5TextConfig(vocab_size=64,hidden_size=32,intermediate_size=64,
            num_hidden_layers=4,num_attention_heads=4,num_key_value_heads=2,head_dim=8,
            linear_conv_kernel_dim=4,linear_key_head_dim=4,linear_value_head_dim=4,
            linear_num_key_heads=2,linear_num_value_heads=4,
            layer_types=['linear_attention']*3+['full_attention'],max_position_embeddings=128,
            rope_parameters={'rope_type':'default','rope_theta':1e7,'partial_rotary_factor':.25,
                             'mrope_section':[1,0,0],'mrope_interleaved':True})
        cfg._attn_implementation='sdpa'
        tiny=qwen.Qwen3_5TextModel(cfg).eval().to(dtype)
        once=d3.StateOnce(tiny);encoder=d3.PromptEncoder(tiny)
        prefix_ids=[1,2,3];branch_ids=[[4,5,6],[7,8]]
        with torch.inference_mode():
            prefix=tiny.embed_tokens(torch.tensor([prefix_ids]))
            prefix_pos=torch.arange(3).view(1,1,-1).expand(3,1,-1)
            cache=once.state(prefix,tiny.rotary_emb(prefix,prefix_pos))
            branches=tiny.embed_tokens(torch.tensor([[4,5,6],[7,8,0]]))
            branch_pos=torch.arange(3,6).view(1,1,-1).expand(3,2,-1)
            split=once.questions(cache,branches,[3,2],tiny.rotary_emb(branches,branch_pos))
            full=[]
            for ids in branch_ids:
                embeds=tiny.embed_tokens(torch.tensor([prefix_ids+ids]))
                hidden=encoder(embeds,torch.ones(1,3+len(ids),dtype=torch.long),blocks=d3.StateBlocks([(0,3)]))
                full.append(hidden[0,-1])
            full=torch.stack(full)
        check('tiny_d3_state_once_vs_per_row_'+dtype_name,split,full,2e-6 if dtype==torch.float32 else .02)
        cases['tiny_d3_'+dtype_name]={'config':cfg.to_dict(),'prefix_ids':prefix_ids,'branch_ids':branch_ids,
            'state_once':raw(split),'per_row':raw(full),'parameters':sum(p.numel() for p in tiny.parameters())}
    binary_path=a.output.with_suffix('.safetensors')
    save_file(binary,str(binary_path),metadata={'provenance':json.dumps({'schema':'reax-boundary-tensors-v1','reax_engine_revision':REAX_REVISION,
        'release_revision':RELEASE_REVISION,'seed':'20261210','gpu_used':'false',
        'contents':'synthetic inputs and reference states; trained-head-derived logits; no actual trained weights'},sort_keys=True)})
    sources=[a.release/'engine/engine/pplx_engine.py',a.release/'engine/engine/backends/karpo_gemma.py',
             a.release/'part-d3u/d3_runtime.py',Path(qwen.__file__),Path(gemma.__file__)]
    out={'schema':'reax-boundary-reference-v1','reax_engine_revision':REAX_REVISION,'release_revision':RELEASE_REVISION,
         'environment':{'torch':torch.__version__,'transformers':transformers.__version__,'torch_hip':getattr(torch.version,'hip',None),
                        'python':sys.version,'safetensors':importlib.metadata.version('safetensors'),
                        'kernel_bindings':d3.kernel_report(),
                        'gpu_visibility':{k:os.environ[k] for k in ('HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','CUDA_VISIBLE_DEVICES')},
                        'gpu_used':False,'threads':torch.get_num_threads()},
         'source_sha256':{str(path):sha(path) for path in sources},'source_manifest_sha256':sha(a.source_manifest),
         'checks':checks,'cases':cases,
         'binary_fixture':{'filename':binary_path.name,'sha256':sha(binary_path),'bytes':binary_path.stat().st_size,
                           'tensor_count':len(binary),'trained_weights_included':False},
         'limits':['Synthetic tiny inputs, no trained backbone loaded.','No native Gufo GPU comparison has run.',
                   'Torch2.13ROCm differs from release Torch2.14CUDA; Transformer source is exact5.17.0.',
                   'CPU FP16 candidate is diagnostic and does not qualify native GPU arithmetic.']}
    a.output.write_text(json.dumps(out,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({'output':str(a.output),'sha256':sha(a.output),'checks':len(checks),'all_passed':all(c['passed'] for c in checks),
                      'gpu_used':False,'cases':list(cases),'projection_fp16_difference':cases['projection']['candidate_max_abs_error']}))

if __name__=='__main__':main()
