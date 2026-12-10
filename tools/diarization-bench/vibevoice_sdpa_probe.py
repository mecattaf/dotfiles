#!/usr/bin/env python3
"""Finite GPU dispatch probe using the exact installed Transformers helper.

No pretrained weights, tokenizer, audio, generation, or dataset labels are
loaded. The caller owns the GPU lock; combine with vibevoice_sdpa_record.py.
"""
import json
import math
from types import SimpleNamespace

import torch
from transformers.integrations.sdpa_attention import sdpa_attention_forward


if not torch.version.hip or not torch.cuda.is_available():
    raise RuntimeError("SDPA probe requires visible ROCm GPU")
module = SimpleNamespace(num_key_value_groups=7, is_causal=True)
for query_rows, key_rows, kind in [(2310, 2310, "prefill"), (1, 2311, "decode")]:
    # Qwen2 q_proj.view(B,T,28,128).transpose(1,2).
    query = torch.zeros((1, query_rows, 28, 128), device="cuda", dtype=torch.bfloat16).transpose(1, 2)
    if kind == "prefill":
        # The initial DynamicCache retains the original transposed projection.
        key = torch.zeros((1, key_rows, 4, 128), device="cuda", dtype=torch.bfloat16).transpose(1, 2)
        value = torch.zeros_like(key, memory_format=torch.preserve_format)
    else:
        # Appending with torch.cat(dim=-2) creates a contiguous head-major cache.
        key = torch.zeros((1, 4, key_rows, 128), device="cuda", dtype=torch.bfloat16)
        value = torch.zeros_like(key)
    with torch.inference_mode():
        output, _ = sdpa_attention_forward(module, query, key, value,
                                           attention_mask=None, dropout=0.,
                                           scaling=1. / math.sqrt(128))
    torch.cuda.synchronize()
    if list(output.shape) != [1, query_rows, 28, 128] or not torch.isfinite(output).all():
        raise RuntimeError("SDPA probe produced invalid shape/values")
    print(json.dumps({"kind": kind, "output_shape": list(output.shape),
                      "dtype": str(output.dtype), "finite": True}), flush=True)
