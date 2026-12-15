Independent REAX numerical reference preparation completed without GPU access.
All heavy imports and numerical work ran on strix-coordinator through its
runtime-test wrapper and the existing profile-derived Python closure helper.
HIP/ROCR/CUDA visibility variables were explicitly empty; every test tensor was
on CPU. No trained backbone or model service was loaded. Only the two small
real FP32 decision heads were read from Library.

The upstream code provides credible portable reference paths. The released
D3 runtime uses Transformers' generic Torch Gated DeltaNet/convolution when
FLA is absent, its per-row PromptEncoder or state-once cache path, and SDPA;
its sdpa_backends explicitly preserves ROCm's default choices. D3_FAST=0 and
D3_FUSED=0 disable optimized kernels/graphs; D3_STATE_ONCE=0/1 compares per-row
and shared-prefix paths. The engine's generic KarpoGemmaBackend selects
Transformers Gemma4TextModel with explicit shared/branch sliding/global masks,
BF16 or FP32, and SDPA. CUDA in the Torch API/device name is compatible with
ROCm and is not itself a NVIDIA-only dependency. PplxEngine's optimized full
DeltaNet path still imports FLA; setting its convolution option alone does
not make the entire PplxEngine a generic Torch reference.

Exact source pins are retained in
`/tmp/reax-reference-prep/reference-sources.json`: REAX release
5fe7ccea482bc7d63c65296eae1df5763ce04564 and engine
2cccfee650459a3f49fdf33cef1080ac12ac55f6; 14 release/source file hashes; six
Transformers source hashes. The exact Transformers 5.17.0 wheel is 12,295,140
bytes, SHA256 78ec1ce21579b38dfb83950a0658cd119f87212a2fcfdff478096ce9d6c03801.
`prepare_reference_sources.py` verifies/extracts that software source wheel,
installs no dependencies, and supports offline use. The generator verifies
pinned sources before importing them.

This source pin mattered immediately: compute's existing closure has
Transformers 5.23; 5.17 expects grouped Q/K heads to be explicitly repeated to
the value-head count. The shipped D3 StateOnce does exactly that. A verified
5.17 source overlay worked with existing Torch 2.13.0+rocm10.1.0/HIP 7.16.26385,
Python 3.13.14 and safetensors 0.8.0. Release CUDA Torch 2.14 versus compute ROCm
Torch 2.13 remains an explicit environment difference.

`boundary_reference.py` produced 23 passed CPU checks, then reproduced its
JSON and binary byte-for-byte in an independent second process. It invokes
actual pinned source functions/modules rather than reimplementing model math.

- Qwen/REAX RMS and gated RMS matched exactly with BF16 checkpoint dtypes;
  Gemma normalization, partial Qwen RoPE, and BF16 projections are retained.
  A labeled FP16 projection candidate differs by 0.00146484375 and makes no
  claim of native GPU equivalence.
- Source chunk/recurrent DeltaNet, prefix continuation and causal convolution
  were compared in FP32/BF16; D3 two-call prefix-bidirectional SDPA matched its
  dense mask exactly. Small FP32 DeltaNet errors were at most 5.96e-8.
- Actual Karpo masks and virtual gathers matched exactly. Released Gemma
  geometry 32Q/16KV/head256 local and 32Q/4KV/head512 global at T=5 includes
  actual-source normalization/RoPE, raw projected/normed/rotated tensors and
  correct global pre-norm K=V semantics. Attention scale is 1.0, not D^-0.5.
- Released D3 geometry 16K/48V/head128, T=5, prefix2 retains raw grouped Q/K,
  value/beta/log-decay, outputs and FP32 prefix/final states. Split output max
  error 1.52587890625e-5; split state max 4.470348358154297e-8. Recurrent versus
  chunked output max 4.76837158203125e-7.
- Real trained FP32 head matrices 255x5376 and 255x5120 were applied to
  deterministic full-width BF16 hidden rows. Full inputs and 255-way pre/post-
  softcap logits, seven-option probabilities, temperatures 1.0/1.046 and sample
  traces are retained. The weights themselves stay in Library. K head SHA
  ccb630d849aed395b9a61cf72cd375cf6f91ccd133998df691cc7185aa82b90a;
  D3 head SHA a60b7a43b4d5698c426338695daf1ce02d6e8c536ce56a980664330246ee88d7.
- Complete tiny official Gemma and four-layer D3 hybrid stacks ran. D3
  StateOnce versus per-row PromptEncoder max error 2.384185791015625e-7 in FP32,
  exact in BF16. These test source API/computation contracts, not trained quality.

Final retained artifacts exist on NAS and compute under
`/tmp/reax-reference-prep`:

| Artifact | Bytes | SHA256 |
| --- | ---: | --- |
| boundary-reference.json | 522166 | 14fae9f551f164d07f97fc7a30e1fee0d647e16d16832d93bb229090e899f606 |
| boundary-reference.safetensors | 7820508 | 8808996416b77b148a4da3d807d505b93f92f9556b391d608a494c1579023d64 |
| native-layout.json | 3400 | f2605f9eaee5e319ec569d546c02f60c89aaffc5a59cc827980029a2b2f3beee |

The external binary holds 44 tensors and no actual trained weights. Origins are
labeled synthetic input/weight, generated reference state/output, or actual-
trained-head-derived output. Retain the external binary in Library/compute and
the compact JSON, scripts, hashes, recipe and receipts in Git.

The independent layout review initially raised native Q/K `head % 16` versus
HF repeat_interleave grouping. The donor owner showed the converter's deliberate
grouped-to-tiled permutation across all V/gate/rate/state-dependent weights;
the concern is resolved. Native head j maps to HF `(j%16)*3+j//16`, making
native key j%16 agree with HF key floor(HFhead/3). The companion native-layout
file retains all 48 indices, affected fixture axes and pinned converter evidence.
Source states are [B,H,key,value]; native cache states are [H,value,key] for B=1,
so head permutation and the final two axes' transpose are required. The source
converter is llama.cpp 1579b02545274244eb159d204218d8dfab37baf0,
conversion/qwen.py 507–518, 558–582, 687–734. This mapping must be applied before
using the raw official fixtures to judge native recurrence kernels.

Two limits remain material. First, the generic Karpo BF16 reference does not
directly qualify the release's W4A4 NVFP4 arithmetic: decoding weights alone
is W4A16. A complete K reference needs the already-proven software activation
quantizer too; its key mapping must handle the release's
model.language_model. prefix, which the generic backend does not currently
strip. No 62 GB extra reference export was produced. Second, Gufo donors use
FP16 arithmetic in places where the official stack uses BF16. These references
make those numerical differences measurable; they do not prove full ensemble
quality or GPU parity in advance.

Ready-to-copy files: README.md, boundary_reference.py, reference-sources.json,
prepare_reference_sources.py, boundary-reference.json, native-layout.json,
cpu-check-receipt.json, cpu-check.stdout/stderr, repeat-check.stdout/stderr,
FUTURE-GPU-REFERENCE.md, future_d3_reference.py and
future-reference-request.json. The future caller delegates a single offline
request to upstream D3.from_pretrained/system_one, forces generic Torch options,
pins sources, and exits. Its GPU path is unexecuted. Future commands use the
existing nonblocking flock GPU lock and runtime-test --allow-gpu, never a new
lock registry or polling loop. The two initial setup failure receipts document
corrected synthetic dtype/grouping mistakes; all warnings were retained.

Our tools are MIT; imported REAX engine is MIT with Apache-2.0 adapted portions,
release D3 runtime and Transformers are Apache-2.0. No upstream source was
vendored into the new scripts. No GitHub writes, model serving changes or GPU
work were performed by this lane.
