<!-- SPDX-License-Identifier: MIT -->
# Karpo reference: released NVFP4 weights, W4A16 and emulated W4A4

`karpo_reference.py` is the same-hardware Torch reference for REAX 1.4's Karpo
part. It runs the release's own `KarpoGemmaBackend` (kernel `reference`:
padded batches, dense per-layer-type masks, Transformers 5.17.0
`Gemma4TextModel`, SDPA, BF16, the registry's default batching). It drives the
backend through the shared harness `gemma_reference.py` (S4): `encode_request`
as `reax14_core` does, the same request files, per-request records, traces,
`--resume` and `.meta.json`. Only the weight source differs from the registry
backend:

- The model is built on `meta` in BF16, allocated on the run device and
  initialised by its own `_init_weights` (non-persistent buffers only: RoPE
  `inv_freq` per layer type and `embed_scale`). Every non-projection text tensor
  (embedding, norms, layer scalars) is then copied bit for bit from the released
  `part-karpo` checkpoint, with the key prefix `model.language_model.` stripped
  and `quantization_config` removed, as the release's own standalone loader does
  (`engine/backends/karpo_packed.py`, `load_text_cpu`). The adapter refuses to
  run unless the unloaded state is exactly the NVFP4 projections.
  `from_pretrained(device_map=...)` is not used because it requires
  `accelerate`, which the compute Torch closure lacks.
- The 410 decoder projections are decoded per tensor on the run device by the
  upstream code (`engine/nv4_ct.py` `Nvfp4Linear(...).dequant()`), rounded once
  to BF16, and copied into their parameters in row chunks of 1,024. There is no
  62 GB export and no host copy of the dense weights. Peak during load is the
  weights plus one tensor: one decode chunk (bounded at 0.81 GB for
  `down_proj`) on the device, and one checkpoint tensor read on the host (the
  2.82 GB embedding). The `.meta.json` `load` record holds
  `cuda_peak_minus_after`, `host_rss_anon_peak_minus_after` and the bounds.
- `--weights-manifest` checks the SHA256 of every decoded tensor's BF16 bytes
  against the CPU equivalence receipt. That receipt was proved bit-identical to
  the native GGUF, so a GPU decode cannot silently differ.
- `KarpoGemmaBackend.encode` keys a single-question request's marker rows `q`
  (`engine/backends/karpo_gemma.py` line 125). The shared harness looks the
  trace key up in the request's questions and raises `KeyError: 'q'`. The
  adapter maps `q` to the request's only question id for traces; this has no
  numerical effect. `gemma_reference.py` itself is unchanged.

This is **W4A16**: the released W4A4 activations are not quantized. The adapter
never loads the original BF16 Karpo checkpoint
(`MachinePulseAI/karpo-decision-31B`), and the release does not ship it.

## Converter equivalence (evidence/gpu/o2-karpo-converter-equivalence.json)

`tools/nvfp4_gguf_equivalence.py` decodes all 410 projections on the CPU with
the upstream `CtCheckpoint` and `Nvfp4Linear.dequant`, rounds them to BF16 with
Torch and compares every value with
`karpo-NVFP4-dequant-BF16-f32readout.gguf`. It also compares:

- the 421 F32 norm and layer-scalar tensors (widened from BF16),
- the embedding, bit for bit,
- the F32 readout, against `readout.safetensors`,
- the generated `rope_freqs` (64 x 1.0, then 1e30), against the converter formula.

Every GGUF tensor must map to a source tensor. The receipt holds per-projection
mismatch counts, global scales and BF16 SHA256 values.

## What the release does to Karpo activations (for O6)

All citations are to the release `decisionmodels/REAX-1.4@5fe7ccea` (engine
`2cccfee6`).

1. **Which parts.** The release config runs Karpo as `precision: nvfp4`,
   `kernel: packed`, `stream_precision: nvfp4`, `nvfp4_dir: part-karpo`
   (standalone) (`engine/reax14/reax14-release.json` lines 25-43). With
   `nvfp4`, all seven projection kinds of every layer become `Nvfp4Linear`
   (`engine/backends/karpo_packed.py` lines 152 and 185). That is 410 modules:
   q, k and v (no v on the ten K=V global layers), o, gate, up and down.
   Embeddings, norms, attention softmax, residual adds and the F32 readout are
   not FP4. The fused norm/MLP activation quantizers are installed only for
   `fp8_rowwise` (line 99; `preloaded_precision` is `nvfp4` by line 219). The
   packed layers call the backend's own projection modules (docstring
   lines 16-18).
2. **Scale type: static global, dynamic block.** `part-karpo/config.json`
   `quantization_config.input_activations` sets `dynamic: "local"`,
   `observer: "static_minmax"`, `strategy: "tensor_group"`, `group_size: 16`
   and `scale_dtype: float8_e4m3fn` (lines 24-33). The per-tensor global scale
   is calibrated: it is the checkpoint's `input_global_scale` =
   448*6/amax(x_calib) (`engine/nv4_ct.py` lines 2-4 and 11). The per-16 block
   scales are computed at run time from the actual activations. The release
   uses g = 1/input_global_scale, inverted once in F32 on the host (`nv4_ct.py`
   lines 49-53).
   `engine/scales/nvfp4-act-amax-max512.json` is **not** used for Karpo. Its keys
   (`in_qkvz`, `out`, `gu`, `down`, `qkv`, `o`) are Qwen3.5/D3 groups, read
   only by the Qwen-native `nvfp4_scales` option (`engine/pplx_engine.py`
   lines 517 and 524; `engine/reax14/reax14_precision.py` lines 47-49).
   The release runs D3 in FP8 (`reax14-release.json` line 59).
3. **Rounding** (`engine/fp4_triton.py` `_quant16`, lines 16-27, called by
   `nvfp4_quant_static`, lines 129-135, from `Nvfp4Linear.forward`,
   `nv4_ct.py` line 71). The input is the BF16 projection input, read as F32.
   For each 16-element block of each row:
   - s8 = E4M3(min(amax_block / (6g), 448)), rounded to nearest with ties to
     even, using IEEE `div_rn`;
   - sf = max(s8*g, 1e-30);
   - q = clamp(v/sf, -6, 6), using IEEE division;
   - E2M1 code by the thresholds >0.25, >=0.75, >1.25, >=1.75, >2.5, >=3.5 and
     >5.0 (round to nearest, ties to even); the sign is `q < 0`, so -0 encodes
     as +0.
4. **GEMM.** `F.scaled_mm` two-level block-scaled FP4 MMA
   (`nv4_ct.py` lines 72-77): scale_a = [block scales, g], scale_b = [weight
   block scales, 1/weight_global_scale], with both global scales in the
   epilogue and the output in BF16. The release image is torch 2.14.0+cu130
   (`engine/reax14/Dockerfile` line 16) and `F.scaled_mm` was used
   (`engine/reax14/HFDI-SPEED.md` NVFP4 section).
5. **Consequences for an emulation.**
   - Quantization is row-local. The global scale is static and blocks run along
     K within a row, so packing, padding and batch composition cannot change
     it. Computing only the marker rows in the last layer is also exact.
   - Activations above the calibrated amax saturate. With s8 capped at 448, the
     largest representable magnitude is 6*448*g = 2688/input_global_scale.
   - Calibrated amax ranges, from the checkpoint scales:

     | Projection | Calibrated amax range | Lowest at | Highest at |
     |---|---|---|---|
     | q/k/v input | 55.4 to 4527 | L59 | L7 |
     | o_proj input | 15.5 to 22.5 | L3 | L47 |
     | gate/up input | 15.4 to 303 | L32 | L11 |
     | down_proj input | 101 to 2916 | L45 | L15 |

6. **Upstream's own emulation.** `engine/bench/nv4_check.py` lines 35-43 and 68
   define `fake_quant(x, g) @ dequant(W)^T` in F32. HFDI-SPEED.md reports the
   module within 0.17% relative of that emulation. It also reports NVFP4-Karpo
   vs FP8 field flips of 58 / 2,360 and 1,068 / 48,330 (2.2%), as a prior for
   the W4A4 effect size.

`--activation nvfp4` implements points 2 and 3 exactly
(`tools/nvfp4_torch_emulation.py`: plain F32 Torch, no float8 dtypes). Before a
model run, it must reproduce all 32 static goldens (28,256 inputs: codes, scale
bytes and decoded F32 bits) **on the run device**. On CPU it also matched the
NumPy oracle `tools/nvfp4_reference.py` on 2,621,440 random values, including
zero and saturation blocks. It cannot reproduce point 4 bit for bit. There are
two GEMM options:

- `--a4-gemm bf16` (default): the dequantized activation is rounded to BF16 and
  multiplied by the BF16 W4A16 weight.
- `--a4-gemm fp32`: (E2M1*s8) times the BF16 weight in F32, times g, with one
  BF16 rounding. This is closest to upstream's `nv4_check` emulation; the only
  extra rounding is the weight's single BF16 rounding.

Label results "W4A4-emulated (activation rounding only)", never W4A4.

## Running

The GPU payload is `karpo_reference_payload.sh`, staged as
`/tmp/reax-gpu-qualification/run/payloads/karpo_reference.sh`. NEED is 85 GiB
(61.4 GB of BF16 weights, a 0.81 GB decode chunk, activations for 32,768
padded tokens, and the HIP runtime); the time budget is 3,000 s. Run it through
the S1 kit:

```
bash run/gpu_job.sh g1-karpo-w4a16 run/payloads/karpo_reference.sh 3000 85
```

The payload follows S4's `payloads/torch_ref.sh`. It reads the S2 P-set
(`data/pset.requests.jsonl`, `pset.official.jsonl`, `pset.trace-ids.txt`),
traces every row flagged `"trace": true`, and resumes. Its outputs go to
`/tmp/reax-gpu-qualification/refs/torch-karpo-<label>/`:

- `results.jsonl`, one line per request in the `gemma_reference.py` record
  format: `id`, `part`, `tokens`, `items`, `probabilities`, `options`,
  `answers`, `official_tokens`, `tokens_match_official`, `wall_s`, `trace`;
- `results.meta.json`: pins, versions, label and precision, load memory, the
  weights-manifest check, and the activation self-test;
- `traces/<safe-id>-<sha8>/NNN.{layers,final,logits255}.npy` for each traced
  question. `layers` is [60, 5376]: each decoder layer's output at the marker row.

`<label>` is `w4a16`, the default and G1's run. For O6,
`KARPO_ACTIVATION=nvfp4` gives `w4a4emu-bf16`, and adding `KARPO_A4_GEMM=fp32`
gives `w4a4emu-fp32`.

The CPU modes `--cpu-dry-run` (first six layers, the full code path) and
`--encode-only` (token counts only, delegated to `gemma_reference.py`) need no
GPU.

## CPU dry runs (strix-coordinator, GPUs hidden)

`karpo_reference_dryrun.json` records them. In brief:

- **Encode-only on the 44-row P-set.** Tokens match the published run for all
  40 rows that have Karpo tokens; the other 4 rows have no official Karpo
  count.
- **`--cpu-dry-run` with six layers, two P-set requests, one traced.** Each of
  `w4a16`, `w4a4emu-bf16` and `w4a4emu-fp32` passed:
  - all 41 decoded projections matched the manifest SHA256;
  - the emulation self-test passed on the CPU;
  - tokens matched the published counts;
  - the probability re-derivation error from the traced logits was 0.
- **Host memory during load.** Peak anonymous memory was 0.46 GB above the
  loaded state, within the 2.82 GB one-tensor bound. The six-layer model holds
  8.68 GB of parameters.
- **Six-layer residuals.** Against W4A16, the emulated W4A4 residuals differ by
  1.0-2.0% relative (L2) per layer. These six-layer probabilities are not
  meaningful answers.
