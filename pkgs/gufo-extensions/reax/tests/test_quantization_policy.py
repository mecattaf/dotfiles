#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Failure-boundary tests for decision-head/layout precision preservation."""
import importlib.util
from pathlib import Path
import unittest

p=Path(__file__).resolve().parents[1]/'tools/inspect_quantization_policy.py'
spec=importlib.util.spec_from_file_location('policy',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def reference():
    def tensor(shape,kind,size,hashed=None):
        result={'shape':shape,'type_name':kind,'elements':__import__('math').prod(shape),'payload_bytes':size}
        if hashed:result['payload_sha256']=hashed
        return result
    return {'schema':m.SCHEMA,'kind':'snapshot','path':'synthetic-reference.gguf','file_bytes':5280000,
        'component':'d3u','metadata':{'general.architecture':'qwen35','general.file_type':32,
            'reax.checkpoint':'d3-ultra','reax.release_revision':m.RELEASE,'reax.source_revision':m.SOURCES['d3u'],
            'qwen35.embedding_length':5120,'qwen35.block_count':64,'reax.layer_executions':64,
            'reax.attention':'prefix_bidir','reax.temperatures':[1.046,1.0,1.0,1.0]},
        'tokenizer_encoded_record_sha256':{'tokenizer.ggml.tokens':'known-token-array-hash'},
        'tensors':{
            'reax.readout.weight':tensor([255,5120],'F32',5222400,'trained-head-payload'),
            'token_embd.weight':tensor([2,32],'BF16',128,'embedding-payload'),
            'blk.0.ffn_gate.weight':tensor([4,32],'BF16',256),
            'blk.0.ssm_alpha.weight':tensor([48,32],'BF16',3072,'alpha-payload'),
            'blk.0.ssm_beta.weight':tensor([48,32],'BF16',3072,'beta-payload'),
            'blk.0.ssm_out.weight':tensor([32,32],'BF16',2048,'out-payload'),
            'blk.0.ssm_a':tensor([48],'F32',192,'state-scale-payload'),
            'output_norm.weight':tensor([5120],'F32',20480,'final-norm-payload')},
        'summary':{'fixture':'small synthetic metadata, not a model artifact'}}

def candidate():
    result=reference();result['path']='synthetic-candidate.gguf';result['metadata']['general.file_type']=7
    t=result['tensors']['blk.0.ffn_gate.weight'];t.update(type_name='Q8_0',payload_bytes=136)
    return result

class PolicyTests(unittest.TestCase):
    def check_result(self,target):return m.compare(reference(),target,'d3u','q8-conservative')
    def test_correct_q8_mix_preserves_trained_readout(self):
        result=self.check_result(candidate())
        self.assertTrue(result['artifact_policy_passed']);self.assertFalse(result['runtime_and_quality_qualified'])
        self.assertEqual(result['requantized_tensor_count'],1)
    def test_default_quantizer_must_not_quantize_custom_head(self):
        target=candidate();target['tensors']['reax.readout.weight']['type_name']='Q8_0'
        with self.assertRaisesRegex(ValueError,'decision head'):self.check_result(target)
    def test_same_head_type_does_not_hide_changed_head_bytes(self):
        target=candidate();target['tensors']['reax.readout.weight']['payload_sha256']='different'
        self.assertIn('protected tensor bytes changed: reax.readout.weight',self.check_result(target)['errors'])
    def test_alpha_beta_and_ssm_output_cannot_silently_change_paths(self):
        for name in ['ssm_alpha.weight','ssm_beta.weight','ssm_out.weight']:
            target=candidate();target['tensors']['blk.0.'+name]['type_name']='Q8_0'
            self.assertFalse(self.check_result(target)['artifact_policy_passed'],name)
    def test_rope_attention_and_temperature_metadata_are_semantic(self):
        for key,value in [('reax.attention','causal'),('qwen35.rope.freq_base',10000),('reax.temperatures',[1,1,1,1])]:
            target=candidate();target['metadata'][key]=value
            self.assertIn('semantic metadata changed: '+key,self.check_result(target)['errors'])
    def test_token_ids_and_vocabulary_bytes_must_match(self):
        target=candidate();target['tokenizer_encoded_record_sha256']['tokenizer.ggml.tokens']='changed'
        self.assertIn('tokenizer metadata bytes changed',self.check_result(target)['errors'])
    def test_tensor_geometry_and_name_set_must_match(self):
        target=candidate();target['tensors']['blk.0.ffn_gate.weight']['shape']=[2,64]
        self.assertIn('tensor geometry changed: blk.0.ffn_gate.weight',self.check_result(target)['errors'])
        target=candidate();del target['tensors']['blk.0.ssm_a']
        self.assertIn('tensor name set changed',self.check_result(target)['errors'])
    def test_unknown_small_tensors_are_preserved(self):
        target=candidate();target['tensors']['blk.0.ssm_a']['payload_sha256']='changed'
        self.assertIn('protected tensor bytes changed: blk.0.ssm_a',self.check_result(target)['errors'])
    def test_planner_protects_head_gate_out_and_embedding(self):
        plan=m.plan(reference(),'d3u','q8-conservative')
        self.assertEqual([x['name'] for x in plan['changed_tensors']],['blk.0.ffn_gate.weight'])
        self.assertEqual(plan['source_payload_bytes']-plan['estimated_target_payload_bytes'],120)
    def test_wrong_release_is_not_a_reference(self):
        target=candidate();target['metadata']['reax.release_revision']='different'
        with self.assertRaisesRegex(ValueError,'pinned component contract'):self.check_result(target)
    def test_candidate_file_tag_must_match_tensor_policy(self):
        target=candidate();target['metadata']['general.file_type']=15
        self.assertIn('candidate general.file_type must declare MOSTLY_Q8_0 (7)',self.check_result(target)['errors'])
    def test_large_protected_hash_is_streamed_in_bounded_chunks(self):
        class VirtualPayload:
            def __init__(self):self.largest=0
            def __getitem__(self,key):
                size=key.stop-key.start;self.largest=max(self.largest,size)
                return b'x'*size
        source=VirtualPayload();size=9*1024*1024+17
        digest=m.sha_window(source,1024,size)
        self.assertEqual(digest,__import__('hashlib').sha256(b'x'*size).hexdigest())
        self.assertLessEqual(source.largest,4*1024*1024)

if __name__=='__main__':unittest.main()
