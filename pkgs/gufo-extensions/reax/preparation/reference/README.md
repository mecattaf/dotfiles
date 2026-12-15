<!-- SPDX-License-Identifier: MIT -->

These are development references for the native Gufo REAX port. No service is
provided. The CPU generator loads the two small released FP32 readout matrices,
constructs only tiny randomly initialized backbones, and explicitly hides GPUs.
It uses the actual released REAX/D3 functions and exact Transformers 5.17.0
source. It does not claim trained-backbone or native GPU parity.

`boundary-reference.json` records numerical toy cases, source hashes, versions,
23 passed checks, fixed-geometry tensor references, and samples of real-head
outputs. The external `boundary-reference.safetensors` holds 44 tensors:
synthetic inputs/weights, generated reference states/outputs, and real-trained-
head-derived logits. It contains no actual trained weights. Keep the 7.8 MB
binary in Library/compute, with its hash and generation recipe in Git.

| Artifact | Bytes | SHA256 |
| --- | ---: | --- |
| `boundary-reference.json` | 522166 | `14fae9f551f164d07f97fc7a30e1fee0d647e16d16832d93bb229090e899f606` |
| `boundary-reference.safetensors` | 7820508 | `8808996416b77b148a4da3d807d505b93f92f9556b391d608a494c1579023d64` |

Both files reproduced byte-for-byte in an independent second CPU process on
strix-coordinator. The JSON refers to tensors by safetensors key, shape, dtype,
and origin. All complete arrays are retained in JSON or the binary.

Regenerate on compute, using the existing compute Python closure helper:

```bash
fleet-exec strix-coordinator --cwd /tmp/reax-reference-prep -- \
  python3 prepare_reference_sources.py \
  --wheel /tmp/reax-reference-prep/transformers-5.17.0-py3-none-any.whl \
  --destination /tmp/reax-reference-prep/vendor

fleet-exec strix-coordinator --cwd /tmp/reax-reference-prep -- \
  /home/tom/.local/bin/runtime-test -- \
  python3 /tmp/reax-model-prep/tools/compute_python.py \
  boundary_reference.py \
  --release /mnt/library/weights/reax-1.4-release \
  --transformers-source /tmp/reax-reference-prep/vendor \
  --output /tmp/reax-reference-prep/boundary-reference.json
```

`prepare_reference_sources.py` verifies/extracts one exact software source wheel,
installs no dependencies, and can operate offline. Omit `--wheel` to fetch its
pinned PyPI URL when absent. `reference-sources.json` pins 14 REAX/release files,
six relevant Transformers source files, exact release/engine revisions, and the
wheel hash. The generator verifies those files before importing source code.

The recorded environment is Torch `2.13.0+rocm10.1.0`, HIP `7.16.26385`,
Transformers `5.17.0`, safetensors `0.8.0`, Python `3.13.14`, two CPU threads.
The installed closure otherwise has Transformers 5.23; the verified source
overlay selects 5.17 without replacing its Torch closure. This matters: the
5.17 GDN primitive expects Q/K heads already repeated to the V-head count;
5.23 contains different grouping behavior. The generator follows the shipped
D3 StateOnce expansion exactly.

Covered boundaries:

- Actual Qwen/REAX RMS and gated RMS; Gemma raw-weight RMS; partial Qwen RoPE;
  BF16 projection with a separately labeled FP16 arithmetic candidate.
- Actual pinned GDN chunk/recurrent scans, prefix continuation and FP32 states;
  causal convolution continuation; D3 prefix-bidirectional two-call SDPA.
- Actual Karpo shared/branch masks and virtual gathers, scale 1.0; released
  Gemma 32Q/16KV/head256 local and 32Q/4KV/head512 global geometry at T=5,
  with actual-source normalization/RoPE and pre-norm global K=V semantics.
- Released D3 16K/48V/head128 geometry at T=5, prefix length2; raw grouped Q/K
  retained, explicit expansion3 recorded, FP32 prefix/final states retained.
- Real FP32 heads255x5376 and255x5120, synthetic BF16 hidden rows of full width,
  full pre/post-softcap logits, option restriction7, temperatures1.0/1.046 and
  full probabilities. Real head weights remain in Library.
- Complete tiny official Gemma stack and four-layer D3 hybrid stacks through
  shipped StateOnce and per-row PromptEncoder, in FP32 and BF16.

The native donor uses binary16 activation/projection paths in places where the
reference uses BF16. The toy CPU FP16 projection differs by 0.00146484375; that
is a diagnostic and does not model every native GEMM rounding. GPU comparisons
must report actual boundary errors rather than treating FP16 as BF16 parity.

`native-layout.json` records the necessary D3 layout bridge. These fixtures
retain the official HuggingFace grouped V-head order. The converter deliberately
permutes every V-head-dependent weight/gate to Gufo's tiled order, so native
head j corresponds to HF head `(j % 16) * 3 + j // 16`. Its key head `j % 16`
then agrees with the official grouped mapping `HF_head // 3`. For values,
decay/beta and outputs, select axis2 with that permutation. For saved states,
select head axis1, then transpose the last two dimensions: official state is
`[B,H,key,value]`, native cache is `[H,value,key]` for B=1. The native recurrence
kernel also starts after Q/K normalization and uses `exp(decay_log)`; compare
at the same boundary. This was independently checked against the exact pinned
llama converter and the native conversion transform list; the modulo mapping
is intentional and is not a native correctness bug.

The released K component is W4A4 NVFP4. Decoding only its weights to BF16 is
W4A16 and changes that arithmetic. A future complete K Torch diagnostic needs
the proven software activation quantizer as well as dequantized weights;
the generic Karpo loader also needs its key mapping extended to handle the
release's `model.language_model.` prefix. The current generator validates
Gemma source computation boundaries and the actual head, not full W4A4 parity.

See `FUTURE-GPU-REFERENCE.md` for unexecuted commands under the existing GPU
lock. `future_d3_reference.py` is a one-shot upstream-runtime caller, not a
serving engine. Its GPU path has not run. The two retained initial failure
receipts document synthetic dtype/grouping mistakes corrected during setup.

Our scripts are MIT. Imported REAX engine code is MIT with Apache-2.0 adapted
portions in pplx_engine; the release D3 runtime and Transformers are Apache-2.0.
The scripts import those external pinned sources rather than vendoring them.
