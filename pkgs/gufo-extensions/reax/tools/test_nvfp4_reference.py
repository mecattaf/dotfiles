#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independent known vectors and tiny two-shard export; never loads a GPU."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np
import nvfp4_reference as n


def shard(path,tensors):
    header,buf,offset={},[],0
    for key,(dtype,array) in tensors.items():
        raw=array.tobytes();header[key]={"dtype":dtype,"shape":list(array.shape),"data_offsets":[offset,offset+len(raw)]}
        buf.append(raw);offset+=len(raw)
    raw=json.dumps(header).encode();raw+=b" "*((-len(raw))%8)
    path.write_bytes(struct.pack("<Q",len(raw))+raw+b"".join(buf))


class ReferenceTests(unittest.TestCase):
    def test_e4m3fn_known_values(self):
        actual=n.e4m3fn(np.array([0,128,1,7,8,56,126,254,127,255],dtype=np.uint8))
        np.testing.assert_array_equal(actual[:8],np.array([0,-0.,1/512,7/512,1/64,1,448,-448],dtype=np.float32))
        self.assertTrue(np.signbit(actual[1]))
        self.assertTrue(np.all(np.isnan(actual[8:])))

    def test_nvfp4_nibble_order_sign_and_reciprocal(self):
        packed=np.array([[0x10,0x32,0x54,0x76,0x98,0xba,0xdc,0xfe]],dtype=np.uint8)
        actual=n.dequantize(packed,np.array([[0x38]],dtype=np.uint8),2)
        expected=np.array([[0,.25,.5,.75,1,1.5,2,3,-0.,-.25,-.5,-.75,-1,-1.5,-2,-3]],dtype=np.float32)
        np.testing.assert_array_equal(actual,expected)
        self.assertTrue(np.signbit(actual[0,8]))

    def test_bf16_ties_signed_zero_subnormals(self):
        actual=n.bf16_bits(np.array([1.00390625,1.01171875,-0.,2**-133,2**-134,3*2**-134],dtype=np.float32))
        np.testing.assert_array_equal(actual,np.array([0x3f80,0x3f82,0x8000,1,0,2],dtype=np.uint16))

    def test_activation_ties_saturation_and_bf16_input(self):
        x=np.array([[.25,.75,1.25,1.75,2.5,3.5,5,-.25,-.75,-1.25,-1.75,-2.5,-3.5,-5,6,-0.]],dtype=np.float32)
        expected=np.array([[0,1,1,2,2,4,4,0,-1,-1,-2,-2,-4,-4,6,0]],dtype=np.float32)
        # max6=>scale1 exactly; positive0 for negative zero follows q<0.
        actual=n.quantize_activation_reference(x,1)
        np.testing.assert_array_equal(actual,expected)
        self.assertFalse(np.signbit(actual[0,-1]))
        huge=np.full((1,16),1e8,dtype=np.float32)
        np.testing.assert_array_equal(n.quantize_activation_reference(huge,1),np.full((1,16),2688,dtype=np.float32))
        off=np.full((1,16),1.00390625,dtype=np.float32)
        np.testing.assert_array_equal(n.quantize_activation_reference(off,1),n.quantize_activation_reference(np.ones((1,16),dtype=np.float32),1))

    def test_invalid_shapes_and_nonfinite_scales(self):
        with self.assertRaises(ValueError):n.dequantize(np.zeros((1,7),dtype=np.uint8),np.zeros((1,1),dtype=np.uint8),1)
        with self.assertRaises(ValueError):n.dequantize(np.zeros((1,8),dtype=np.uint8),np.array([[127]],dtype=np.uint8),1)
        for g in [0,-1,float("nan"),float("inf")]:
            with self.assertRaises(ValueError):n.dequantize(np.zeros((1,8),dtype=np.uint8),np.array([[56]],dtype=np.uint8),g)
        with self.assertRaises(ValueError):n.bf16_bits([float("nan")])

    def make_checkpoint(self,root):
        base="model.language_model.layers.0.self_attn.q_proj."
        a={base+"weight_packed":("U8",np.array([[0x11]*8,[0x22]*8],dtype=np.uint8)),"model.norm.weight":("BF16",np.array([0x3f80,0x4000],dtype="<u2"))}
        b={base+"weight_scale":("F8_E4M3",np.array([[56],[56]],dtype=np.uint8)),base+"weight_global_scale":("F32",np.array([2],dtype="<f4")),base+"input_global_scale":("F32",np.array([3],dtype="<f4")),"model.vision.keep":("F32",np.array([7,9],dtype="<f4"))}
        shard(root/"model-00001-of-00002.safetensors",a);shard(root/"model-00002-of-00002.safetensors",b)
        wm={k:"model-00001-of-00002.safetensors" for k in a}|{k:"model-00002-of-00002.safetensors" for k in b}
        (root/"config.json").write_text(json.dumps({"quantization_config":{"format":"nvfp4-pack-quantized","config_groups":{"g":{"weights":{"num_bits":4,"group_size":16,"type":"float"},"input_activations":{"num_bits":4,"group_size":16,"dynamic":"local"}}}},"dtype":"bfloat16"}))
        (root/"model.safetensors.index.json").write_text(json.dumps({"weight_map":wm}))
        shard(root/"readout.safetensors",{"weight":("F32",np.array([[.2,.3]],dtype="<f4"))})
        return base,wm

    def test_actual_two_shard_export_cross_shard_companions(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"input";root.mkdir();out=Path(d)/"output"
            base,wm=self.make_checkpoint(root)
            result=n.export(root,out,chunk_rows=1)
            self.assertEqual(result["projection_count"],1)
            index=json.loads((out/"model.safetensors.index.json").read_text())
            self.assertEqual(set(index["weight_map"]),{base+"weight","model.norm.weight","model.vision.keep"})
            target=n.Shard(out/index["weight_map"][base+"weight"])
            t=target.header[base+"weight"]
            with target.path.open("rb") as f:
                f.seek(target.start+t["data_offsets"][0]);bits=np.frombuffer(f.read(t["data_offsets"][1]-t["data_offsets"][0]),dtype="<u2").reshape(2,16)
            np.testing.assert_array_equal(bits,np.array([[0x3e80]*16,[0x3f00]*16],dtype=np.uint16))
            self.assertEqual((root/"readout.safetensors").read_bytes(),(out/"readout.safetensors").read_bytes())
            self.assertNotIn("quantization_config",json.loads((out/"config.json").read_text()))
            provenance=json.loads((out/"NVFP4-DEQUANTIZED.json").read_text())
            self.assertEqual(provenance["input_global_scales"][base+"input_global_scale"],3)
            self.assertEqual(provenance["precision"],"NVFP4-dequantized-BF16-W4A16")
            self.assertEqual(n.Shard(out/"model-00002-of-00002.safetensors").view("model.vision.keep").tolist(),[7,9])

    def test_missing_companion_and_bad_offsets_refused(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);base,wm=self.make_checkpoint(root)
            del wm[base+"weight_scale"]
            (root/"model.safetensors.index.json").write_text(json.dumps({"weight_map":wm}))
            with self.assertRaisesRegex(ValueError,"missing NVFP4 companion"):n.preflight(root)
            p=root/"bad.safetensors";raw=json.dumps({"x":{"dtype":"F32","shape":[1],"data_offsets":[0,8]}}).encode()
            p.write_bytes(struct.pack("<Q",len(raw))+raw+b"00000000")
            with self.assertRaisesRegex(ValueError,"tensor size mismatch"):n.Shard(p)

    def test_export_api_chunk_rows_guard(self):
        for rows in [0,-1,True,1.2]:
            with self.assertRaisesRegex(ValueError,"positive integer"):n.export("missing","missing-out",rows)

    def test_wrong_activation_scheme_refused_before_export(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.make_checkpoint(root)
            c=json.loads((root/"config.json").read_text())
            c["quantization_config"]["config_groups"]["g"]["input_activations"]["num_bits"]=8
            (root/"config.json").write_text(json.dumps(c))
            with self.assertRaisesRegex(ValueError,"W4A4 group configuration"):n.preflight(root)


if __name__=="__main__":unittest.main()
