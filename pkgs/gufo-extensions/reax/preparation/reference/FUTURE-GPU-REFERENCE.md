<!-- SPDX-License-Identifier: MIT -->

These GPU commands were prepared, not run or queued. They require the GPU to
be free. Gufo remains the final serving runtime; this invokes the released D3
runtime once for development comparison and exits.

Use the existing lock `/var/tmp/gufo-unlimited-svg/gpu.lock`, with nonblocking
`flock`, and the target's runtime isolation wrapper. Set `REAX_RENDER_NODE` to
the coordinator's selected Strix Halo render node before these commands; it is
not inferred from a potentially different host. No lock is held while waiting.

```bash
fleet-exec strix-coordinator --cwd /tmp/reax-reference-prep -- \
  flock --nonblock /var/tmp/gufo-unlimited-svg/gpu.lock \
  /home/tom/.local/bin/runtime-test --allow-gpu "$REAX_RENDER_NODE" -- \
  python3 /tmp/reax-model-prep/tools/compute_python.py \
  future_d3_reference.py --run-gpu \
  --release /mnt/library/weights/reax-1.4-release \
  --transformers-source /tmp/reax-reference-prep/vendor \
  --state-once 0 --request future-reference-request.json \
  --output d3-per-row-gpu-reference.json

fleet-exec strix-coordinator --cwd /tmp/reax-reference-prep -- \
  flock --nonblock /var/tmp/gufo-unlimited-svg/gpu.lock \
  /home/tom/.local/bin/runtime-test --allow-gpu "$REAX_RENDER_NODE" -- \
  python3 /tmp/reax-model-prep/tools/compute_python.py \
  future_d3_reference.py --run-gpu \
  --release /mnt/library/weights/reax-1.4-release \
  --transformers-source /tmp/reax-reference-prep/vendor \
  --state-once 1 --request future-reference-request.json \
  --output d3-state-once-gpu-reference.json
```

The caller forces native upstream options `D3_FAST=0`, `D3_FUSED=0` and
`D3_STATE_ONCE=0/1` before construction. It requires the exact source hashes,
Transformers5.17, ROCm Torch and `torch-reference` GDN/convolution bindings. It
calls `D3.from_pretrained(..., local_files_only=True, verify='fast')` and
`system_one`; it implements no model math or prompts. It removes the helper's
GPU-visibility overrides only for this explicit future command, before importing
Torch. The CPU fixture generator always requires those variables empty.

`device='cuda:0'` is the PyTorch device namespace for AMD ROCm too. The shipped
D3 `sdpa_backends` function explicitly checks `torch.version.hip` and preserves
ROCm's default SDPA backends; CUDA in a Python API name does not imply a native
NVIDIA kernel. Its optimized fast path is separately gated and is disabled here.

First compare the two upstream answer distributions. Then feed the same request
to the native Gufo provider and compare component logits/probabilities before
the ensemble. The existing external fixtures isolate normalization, RoPE,
attention, recurrence and head errors if a full-forward comparison diverges.
Do not adopt the CPU fixture tolerances as final end-to-end probability budgets.

For K, `engine.registry._karpo(..., kernel='reference', device='cuda:0',
dtype='bf16', attn='sdpa')` selects the existing generic Gemma implementation,
without packed NVIDIA graphs/kernels. It is not directly sufficient for the
released NVFP4 checkpoint: its projections must be decoded, its source key
prefix adapted, and A4 activation quantization explicitly retained to qualify
W4A4. An unmodified BF16 reference would be an explicitly labeled W4A16 baseline.
Do not silently substitute the separate original BF16 Karpo checkpoint.
