# REAX quantization quality plan

Keep the complete 16-bit native reference set. The first new candidate quantizes
Utopia and D3 to integer Q8 while leaving Karpo's already decoded NVFP4 weights
unchanged. This is a controlled comparison candidate, not a replacement for the
reference and not a claim that the published REAX score has been reproduced.
All work recorded here is CPU artifact preparation; GPU correctness and decision
quality remain unmeasured. Q8 is not certified as the right or best precision;
no model is published to Hugging Face as part of this preparation. A publication
decision needs comparative GPU correctness and decision-quality evidence first.

## The precision contracts are different

The exact release configuration is
`engine/reax14/reax14-release.json` at release
`5fe7ccea482bc7d63c65296eae1df5763ce04564`:

| Part | Published serving arithmetic | Retained native reference |
| --- | --- | --- |
| Utopia | `fp8_rowwise`: E4M3 weights per output row and dynamically quantized activation rows | Original BF16 weights, F32 head/norms; native donor uses FP16 paths |
| Karpo | Published compressed-tensors NVFP4 W4A4, with calibrated per-projection activation scales | Those published weights decoded to BF16, explicitly W4A16; F32 head/norms |
| D3 | `fp8`: E4M3 weights per output channel and dynamic per-token activation scales | Original BF16 weights, F32 head/norms; native donor uses FP16 paths |

The exact precision code is `engine/reax14/reax14_precision.py`,
`engine/pplx_engine.py:Linear`, and `engine/backends/karpo_packed.py` in engine
revision `2cccfee650459a3f49fdf33cef1080ac12ac55f6`. The configuration selects
Utopia's row-wise FP8 path; general README language about FP8 blocks is less
specific than this code/configuration.

GGUF Q8_0 is integer block quantization and is not FP8. Q4_K is not NVFP4.
Likewise, storing weights in BF16 does not establish that the native activation
and accumulation arithmetic matches the original BF16 Torch stack. These are
three separate comparisons: port correctness, release precision differences,
and additional GGUF weight quantization. Measure them separately.

## Concrete initial policy

For every part, preserve `reax.readout.weight` as its exact trained F32 payload,
the tokenizer and answer-code metadata, architecture/layout metadata, norms,
RoPE factors and layer scales. Preserve the BF16 token embedding. The F32
decision heads are only 5,222,400 bytes for D3 and 5,483,520 bytes for each Gemma
part; quantizing them buys little and directly perturbs the calibrated decision
projection.

For D3, quantize only its main attention/MLP/QKV/Z projection matrices to Q8_0.
Keep `ssm_alpha.weight`, `ssm_beta.weight` and `ssm_out.weight` BF16; keep
convolution, A/dt and normalization tensors at their original F32 types. The
alpha/beta gates control recurrent updates. Preserving `ssm_out` also preserves
the existing FP16 activation path: the donor's quantized SSM output projection
switches to Q8_1 activation packing, which would add another changed arithmetic
boundary to the first experiment.

For Utopia, the candidate quantizes all 410 decoder projection matrices to
Q8_0, keeps its one token embedding BF16, and keeps all 423 F32 tensors. This
includes the trained readout, norms, proportional RoPE factors and layer scales.
The global layers must continue to use K=V, their 512-wide heads and four KV
heads; local layers retain 256-wide heads and sixteen KV heads. A quantizer
must preserve these facts, not infer a generic Gemma geometry.

Do not quantize Karpo again for this first candidate. Its native BF16 container
already stores values decoded from a four-bit published checkpoint. Re-encoding
those values as Q8 adds a second weight approximation; Q4 adds a larger one.
Neither restores the missing W4A4 activation rounding. Keeping K unchanged
therefore introduces no additional K weight loss relative to our native
reference and lets the U/D changes be assessed clearly. It still does not make
K's W4A16 path equivalent to the released W4A4 path. The eventual fidelity
target remains the original packed weights and calibrated activation behavior,
for which CPU NVFP4 decoding/activation oracles already exist. Memory pressure
does not justify throwing away the higher-fidelity reference; sequential Gufo
execution remains available.

The inspected sizes and exact type policies are:

| Part | Reference bytes | Q8 candidate bytes | Exact candidate tensor inventory |
| --- | ---: | ---: | --- |
| D3 | 51,270,712,160 | 29,879,761,760 | 352 Q8_0, 145 BF16, 354 F32 |
| Utopia | 61,418,677,184 | 33,962,369,984 | 410 Q8_0, 1 BF16, 423 F32 |
| Karpo | 61,418,677,600 | Unchanged in initial candidate | 411 BF16, 423 F32 |

The planner can describe a future Karpo Q8 experiment of 33,962,370,400 bytes,
but no such re-quantization was requested or run in this lane. Container sizes
are weight-file sizes, not GPU resident-memory budgets; workspaces, KV/state,
allocator overhead and the operating system still need memory.

## Reuse the installed quantizer precisely

The existing compute `llama-quantize` is build 9925, source
`ed8c26150e6b0ed6e2635cab75ace5ed121482ca`, binary SHA256
`41eee5721a6ce21aa732b1730ad8f6ece2c6e72b4ba9fa1f8b092b235d703bdb`.
This is separate from the artifact converter pin
`1579b02545274244eb159d204218d8dfab37baf0`. Gufo's conversion workflow already
uses llama-quantize; there is no need to implement new quantization math.

The audited installed source is retained under
`/tmp/reax-quantization-audit/installed`. Its relevant native behavior is:

- `tensor_allows_quantization` selects ordinary multidimensional weights and
  skips norms/convolution. The custom `reax.readout.weight` is otherwise a
  quantizable matrix: it needs an explicit F32 override.
- `--leave-output-tensor` and `--output-tensor-type` special-case `output.weight`,
  not our custom decision head. Use a matching `--tensor-type` expression.
- In this installed version, `--pure` bypasses manual tensor-type overrides.
  Do not combine it with the conservative policy.
- Metadata is copied by the native GGUF writer. The artifact checker verifies
  that copy, including encoded tokenizer records; copying metadata alone does
  not qualify attention execution.
- `--allow-requantize` is not needed for the retained BF16 inputs and should
  stay off. A BF16 container decoded from K is still lossy source lineage,
  even though a quantizer's type test no longer sees a quantized input.

The planner emits argv values, not an executable wrapper. Its D3 overrides are
`--token-embedding-type bf16`, `--tensor-type '^reax\.readout\.weight$=f32'`,
and BF16 overrides for `ssm_alpha`, `ssm_beta`, `ssm_out`. Convolution is explicitly
listed as F32 as well as being skipped by the native quantizer. Root owns the
actual quantization commands and archival receipts.

## Q4 and importance matrices come after a measured baseline

Q8_0 does not use an importance matrix: the exact installed revision's
`ggml/src/ggml-quants.c:quantize_q8_0` explicitly discards `quant_weights` and
calls its normal Q8 reference quantizer. Supplying an imatrix therefore does
not improve or change this candidate's Q8 encoding. The installed quantizer also does
not require one for Q4_K; some very low-bit IQ formats do require it. Providing
an imatrix is not a guarantee of higher decision quality, and Q4_K_M is a mixed
per-tensor policy rather than every matrix being Q4. The installed native
heuristics, tensor overrides and actual output inventory must define that
future candidate explicitly.

A suitable future calibration set uses the exact decision templates, token
labels, readout locations, shared-prefix layout and attention masks. Cover
choice/noul/score, different option counts, Unicode/structured states, short and
long inputs, multi-question requests and D3's request-count temperature buckets.
Use held-out evaluation requests, not the calibration requests, to assess
quality. Existing protocol goldens validate formatting; they are not enough to
calibrate or score a new quantization.

Gufo currently has no importance-matrix collection hook for this extension.
Stock llama-imatrix must not be assumed equivalent: its own graph and causal
attention settings do not establish the extension's prefix-bidirectional D3
blocks or Gemma shared/branch global and sliding masks. An external activation
matrix also needs the correct converted tensor names and feature order. D3's
V-head permutation changes the input feature order of `ssm_out`; a matching
vector length alone does not establish a matching column order. The exact
mapping is retained in `reference/native-layout.json`.

Reuse the native quantizer's external imatrix format and per-column statistics
when a correct decision-pass collector is available. Do not invent a second
runtime or treat a generic language-model perplexity corpus as a substitute for
the decision pass. `--include-weights` / `--exclude-weights` restrict where an
imatrix is applied; they do not themselves protect weights from quantization.

## Checks and the next quality comparison

`tools/inspect_quantization_policy.py` reuses Gufo's GGUF parser and Reader; it
implements no quantization or dequantization algorithm. It compares all tensor
names/shapes, all semantic metadata, encoded tokenizer records, exact expected
types and unchanged small protected payloads against a pinned 16-bit reference.
It also compares raw GGUF head bytes directly to the pinned Library safetensors
head, without numerical conversion. In its default mode, large embeddings and
D3 SSM output matrices are type/shape checked rather than re-hashed; full-file
acquisition/archive hashes and the native copy path are separate evidence.
For an explicit stronger check, `--hash-all-protected` streams every protected
payload through SHA256 in bounded 4 MiB chunks. It requires a freshly read
reference or a matching all-protected snapshot, so a cached small-only snapshot
cannot silently be presented as complete coverage. The later requested D3 full
scan records its own distinct receipt; the original small-only receipt retains
its original coverage rather than being relabeled as a full scan.

D3's actual Q8 candidate passed: all 851 tensor names/shapes, 37 semantic
metadata entries, 13 encoded tokenizer records, 450 small protected payloads
and the complete 5,222,400-byte trained F32 head match. Only
`general.file_type` changes from BF16 (32) to Q8_0 (7). See
`../evidence/d3-q8-artifact-policy.json`. Twelve failure-boundary tests cover a
quantized or altered head, tokenizer/metadata drift, changed shapes/names,
unprotected recurrent matrices, a wrong release identity/file tag and bounded
streaming of large protected payloads.

A second D3 check completed the stronger scan against the canonical Library
reference: all **499 protected tensors**, totaling **5,625,686,016 bytes**,
are byte-identical in the Q8 candidate. This includes the BF16 token embedding,
all 48 large BF16 SSM output matrices, and every F32/gate tensor. Nothing remains
un-hashed within the protected set. See
`../evidence/d3-q8-all-protected-policy.json`; Q8 matrices are intentionally
changed and this byte proof is not an inference-quality measurement.

Utopia's completed Q8 artifact also passed: all 834 tensor names/shapes,
37 semantic metadata entries, 13 encoded tokenizer records and all 423 F32
payloads match its reference. Its 5,483,520-byte trained head matches the pinned
Library source byte-for-byte, raw payload SHA256
`ddc28eb0d84c0b5d84e2f99378de00e4ed5b4df97090da45ff3f59fe22efa7d4`.
The BF16 embedding is type/shape checked by this small-only receipt. See
`../evidence/utopia-q8-artifact-policy.json`. The observed inventory is exactly
410 Q8_0, one BF16 and 423 F32 tensors.

For example, after the completed Utopia candidate has its final name, the
CPU-only check is:

```bash
fleet-exec strix-coordinator --cwd /tmp/reax-quantization-policy -- \
  /home/tom/.local/bin/runtime-test -- \
  python3 /tmp/reax-model-prep/tools/compute_python.py \
  tools/inspect_quantization_policy.py --component utopia \
  --reference /mnt/library/weights/reax-utopia-native-reference/utopia-BF16-f32readout.gguf \
  --candidate /tmp/reax-model-prep/utopia-Q8_0-f32readout.gguf \
  --gufo-parser /tmp/reax-model-prep/gufo_gguf.py \
  --readout-source /mnt/library/weights/reax-1.4-release/part-utopia/readout.safetensors \
  --output utopia-q8-artifact-policy.json
```

`--snapshot-output` retains a baseline inventory, and `--reference-snapshot`
reuses it for later candidate checks. A failed policy check exits nonzero.
The three `*-q8-conservative-plan.json` files describe type/byte policies;
the Karpo one is a plan only. No planner command starts quantization.

Once the GPU is free, compare each candidate part with its own native reference
before comparing ensemble outputs. Keep prompt rendering, attention, option
order, FP32 heads, softcap, temperature tables and equal-weight probability
mixing fixed. Report maximum/mean probability change, argmax agreement grouped
by baseline margin, score expectation changes and confidence/calibration drift.
On labeled held-out data, report the actual Decision Index score plus suitable
probability metrics; top-1 agreement alone can hide changed confidence or score
answers. Include multi-question equivalence and the long-request D3-only cutoff.

Retain source revisions, tool/binary hashes, tensor inventories, raw-head proofs
and exact benchmark requests/results. A successful CPU artifact check or native
module load establishes neither GPU arithmetic parity nor the published SOTA
decision quality.
