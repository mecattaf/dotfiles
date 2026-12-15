# Gemma implementation source

Selected files come from `franzmoca/gemma4-gufo-extension` at
`a71716a9d739a000157202b603dd337272265db5` (published 0.2.2).
The MIT licences for Francesco Moca and the copied Gufo kernels are retained
under the package's `LICENSES/` directory. Kernel headers retain their deeper
upstream revisions.

The namespace is mechanically changed from `gufo::models::gemma4` to
`reax::gemma::native_donor` throughout this copy. The native decision wrapper
also uses the new namespace. This permits coexistence with the original Gemma
extension without duplicate C++ symbols.
Names inherited from the original enclosing `gufo` namespace are explicitly
qualified (`core`, `hip`, `ext`, `cache`, `json`, `quant`, `sampling` and
`ReasoningOptions`). This changes name lookup only, preserving the operators.
`QuantizedRowBytes` and `QuantizedBlockElements` use their pinned Gufo 0.41
public location in `gufo::core`;
the copied projection and quantized block layouts are unchanged.

The only numerical/execution changes in this donor copy are in
`hip/executor.cpp` and `hip/executor.hpp`: `ForwardDecision` runs a full virtual
branch with explicit global attention bounds; `ReadDecisionHidden` copies the
final normalized states at the requested rows. Native projection, rotary,
normalization and attention operators remain the donor's implementations.
The final hidden-state BF16 boundary and dedicated FP32 decision head live
in the adjacent REAX wrapper and decision contract.

The registry-reviewed 0.2.0 source is
`8dcfdbb8fe75cc98e4f44cf739bbb3b49ea41207`. A read-only comparison with 0.2.2
found dense attention, executor and device-model code unchanged. The copied
newer tokenizer accepts optional literal spans (empty for this renderer).
MoE files contain a newer nonfinite-routing fix; REAX selects dense 31B only.
This does not claim that the registry reviewed the newer release.

Every copied file now starts with `// SPDX-License-Identifier: MIT` (added
by REAX, 2026-12-10, V1; the donor files carried no per-file identifier),
as do REAX's own files in this directory unless they name Apache-2.0.

Not copied (2026-12-10, V1): the donor's generative-engine headers that no
REAX source includes, so the release tree carries no unused speculative
decoding, draft tracing or chat-runner code: `engine.hpp`,
`continuation_adapter.hpp`, `cycle_trace.hpp`, `draft_policy.hpp`,
`probe.hpp`, `prompt_lookup.hpp`, `proposal_sampler.hpp`,
`provider_options.hpp`, `reference.hpp`, `runner.hpp`,
`sibling_verification.hpp`, `text_contract.hpp` and `tool_syntax.hpp`.

Layer traces (2026-12-10) add no donor change. REAX's `Engine::Forward` sets
the donor's existing `Executor::SetTapSink` (its per-layer DFlash feature tap)
only for a traced request and clears it afterwards. `ForwardImpl` calls the
tap after each layer's `PostFeedForwardNorm`, so the copied `x_` row is that
decoder layer's output residual (post-feed-forward norm added, layer scale
applied). The REAX sink copies the marker row with `hipMemcpyAsync` on the
executor stream and synchronizes before the next layer reuses `x_`. Executor
arithmetic, kernels and launch order are unchanged; untraced forwards never
set a sink. See `../../TRACES.md` for the boundary definitions.

Decision pass memory (2026-12-10, E1) adds a REAX decision mode to
`hip/executor.{hpp,cpp}` and the HIP-free `hip/decision_pass.hpp`; no kernel,
operator or launch parameter changes. A decision executor (the constructor
taking a `reax::PassAllocator`) takes one scratch block of `PlanDecision`'s
layout and runs `ForwardDecision` only. Its buffers are the ones a
whole-branch binary16-prefill forward writes (no Q8_1 staging, FP32 attention
or GeGLU rows, split partials, WMMA decode packs or logits; it requires
`DeviceModel::half_prefill`). `CreateDecisionCache` points every layer's K at
one slab and every layer's V at another: QkvPost writes a layer's positions
[0, n) and that layer's attention reads only keys below its bound, which is
at most n, before the next layer overwrites the slab on the same stream. The
global K=V layers read their unrotated key dims from their own V cache. The
dense MLP of a decision forward runs over `DecisionMlpChunk` row chunks
(whole when n <= 4096, else near-equal chunks on 128-row token tiles, each at
least 1,921 rows, so `DenseF16GeGluGemm` and the planned `DenseF16Gemm` keep
the whole launch's kernels). The unfused GeGLU routes then stage the down
input in a chunk buffer instead of `x_half_`. Generic executors keep one
chunk of all rows and their original buffers. `ForwardDecision` refuses
branches of 16 rows or fewer, which would take the decode GEMVs.

## Packed NVFP4 GEMM for Karpo (REAX E2, 2026-12-10)

New files `hip/nvfp4_gemm.hpp` and `hip/nvfp4_gemm.hip.cpp` run Karpo's
compressed-tensors NVFP4 projections from the release bytes, without a BF16
or binary16 weight copy.

- The kernel `Nvfp4F16GEMMKernel` is `half_gemm.hip.cpp`'s
  `DenseF16GEMMKernel` (block, wave and stage tiling, LDS swizzle, the
  `sched_barrier` prefetch, the transposing epilogue and the fused GeGLU
  epilogue with `GemmaGeGluValue` and `GemmaHalfOf`) with its Q8_0 weight
  stage replaced by an NVFP4 stage, an FP32 per-row scale in both epilogues,
  and a template choice between one K16 chain (the Q8_0 path's order) and two
  (the binary16 path's order). Changed beyond that: blocks of 8 or 16 waves
  (256 or 512 threads; the donor has 8), and a GeGLU row mapping for 32-row
  wave tiles (16 gate + 16 up rows) besides the donor's 64-row one.
- The decode is ported from Gufo 0.41.0
  (`06aea4c2a05a199eb053e10a14ec6ee4b858673f`)
  `src/models/inkling2/hip/fast.hip`: `nib4_to_half` (L3503-3512: E2M1
  magnitudes looked up as binary16 high bytes with `v_perm_b32`, sign from
  nibble bit 3), `dq_nv16` (L3513-3529: one binary16 multiply by the block
  scale) and `ue4m3` (L47-53: the scale built in FP32 without denormals).
  MIT, `LICENSES/inkling2.txt`. Adaptations:
  - compressed-tensors element order (byte i holds element 2i in its low
    nibble and 2i + 1 in its high nibble) instead of ggml type 40's (byte j
    holds elements j and j + 8 of a 16-value sub-block); two extra byte
    permutes per packed word interleave the nibbles;
  - scales from a separate `[rows][cols / 16]` E4M3FN array instead of four
    scale bytes per 36-byte 64-value block;
  - the lookup table holds E2M1 itself and the scale is the E4M3FN value
    (bias 7, sign bit honoured), where Inkling stores 2 x E2M1 and decodes an
    unsigned scale with bias 8 (scale / 2). Both products are exact in
    binary16 (at most 6 significant bits, magnitudes 2^-10 to 2688);
  - the FP32 global scale is applied per output row after the whole K
    extent (`row_scale` = 1 / weight_global_scale, as nv4_ct.py's `wg0`),
    where Inkling applies a per-expert `escale`.
- Numerics: with two K16 chains every output equals `UnquantizedF16Gemm`
  over the binary16 matrix E2M1 x E4M3FN followed by one FP32 multiply by
  the row scale, bit for bit (tests/gpu/nvfp4_gemm_test.hip.cpp). This is
  not bitwise equal to the earlier binary16 Karpo route, which rounded each
  weight through BF16 (E2M1 x E4M3FN x wg0, then BF16, then binary16) before
  the GEMM.
- Donor changes outside the new files:
  - `weights.hpp`: the three `nv_` fields of `TensorRef` (shared contract
    text).
  - `hip/device_model.{hpp,cpp}`: `DeviceTensor` gains `nv_scales`,
    `nv_row_scale`, `nv_input_global_scale` and `nvfp4()`; `kNvfp4Type`
    (ggml's id 40, used only as a tag; the layout is compressed-tensors') is a
    `HalfPrefillFormat`. The uploader stores an NVFP4 tensor, or a fused
    q|k|v, q|k or gate|up group, verbatim in one allocation (packed rows,
    scale rows, one FP32 row scale per row), refuses widths that are not a
    multiple of 32, non-positive or non-finite global scales and NaN scale
    bytes (0x7F, 0xFF, counted on the device after upload), and copies any
    tensor whose bytes lie outside the mapped files straight from host
    memory at `data` (tensors inside them are staged by shard and offset as
    before). A TensorRef with shard 0xFFFFFFFF (REAX L1's `kDerivedShard`:
    `data` is an opaque identity, bytes only from `Materialize()`) is
    refused rather than read.
  - `hip/executor.cpp` `Project()`: an NVFP4 tensor takes `Nvfp4F16Gemm` at
    every width, narrowing FP32 inputs to binary16 where no producer staged
    them (decode widths, a W8A8 prefill).
