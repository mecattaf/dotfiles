# Quantization options for native REAX

Use the retained 16-bit native artifacts as the comparison baseline. The first
additional candidate uses protected Q8_0 projections for Utopia and D3, with
Karpo unchanged. It keeps all three ensemble members. This is a new numerical
candidate, not a reproduction of released FP8/NVFP4 arithmetic or the published
Decision Index score. GPU execution and quality remain unqualified.

## Existing published quants

The [discovery inventory](preparation/quantization-discovery.md) records bounded
Hub searches, exact revisions, headers and trained-head checks. In that scope,
no complete REAX artifact runs unchanged through the native provider.

| Part | What was found | Compatibility consequence |
|---|---|---|
| Utopia r2 v1 | Original exact checkpoint; differently trained siblings also exist. No exact-v1 public quant found in the recorded searches. | Generic Gemma 4 or another Utopia revision changes the trained model. Produce a derivative of the pinned exact checkpoint. |
| D3-Ultra | Official FP8/INT4/NVFP4 variants and community GGUF Q4/Q5/Q6/Q8 variants. Magnitude Q8 retains an independently verified byte-exact FP32 decision head. | The closest GGUF lacks the native REAX identity/protocol metadata, uses `decision.readout.weight`, and quantizes embedding and recurrent tensors beyond our protected policy. It is not a drop-in file. |
| Karpo | Published NVFP4 source plus other FP8/NVFP4 and GGUF derivatives of the original trained checkpoint. | Other quantization recipes are not the exact machinez NVFP4 payload used by REAX. Community layouts/head conventions also need adaptation. The existing native Gemma path does not directly consume compressed-tensors NVFP4. |

Gufo's supported formats depend on the selected extension and tensor role.
Another provider accepting IQ/NVFP4 does not make those formats available in
these decision backbones. Exact supported kernels and source pins are recorded
in the [runtime audit](preparation/quantization-runtime-audit.md).

## What the Perplexity implementation did

The pinned PPLX 27B artifact has 497 Q8_0 matrices, 353 F32 tensors and one
BF16 full-vocabulary output head. It quantizes its embedding and recurrent
alpha/beta/output projections too. Its repository documents the result and
quality comparisons, but does not publish the exact historical conversion
command. Our recipes are source-verified new recipes, not a reconstruction
claimed as that history.

REAX has a dedicated trained 255-row FP32 decision head. Preserve that actual
head; copying PPLX's BF16 output choice would introduce unnecessary loss.
The D3 candidate also keeps embedding and recurrent alpha/beta/output matrices
BF16. Keeping recurrent output BF16 preserves its existing FP16 activation
path; quantizing it selects the donor's Q8_1 activation branch as well.

## Prepared native policies

| Profile precision | Utopia | Karpo | D3 | Response model ID |
|---|---|---|---|---|
| `sequential-16bit-reference` | BF16 reference | Released NVFP4 decoded to BF16 | BF16 reference | `reax14-native-reference` |
| `sequential-d3-q8_0-candidate` | BF16 reference | Unchanged | Protected Q8_0 | `reax14-native-d3-q8-candidate` |
| `sequential-ud-q8_0-candidate` | Protected Q8_0 | Unchanged | Protected Q8_0 | `reax14-native-ud-q8-candidate` |

Every response reports `qualified:false`. Each factory validates the exact
mode's tensor policy, original geometry, identity, trained head and protocol.
The reference defaults remain strict. Candidate mode requires every designated
Q8 projection; it does not admit an arbitrary mixed-precision fallback.

D3 has 352 Q8_0 /145 BF16 /354 F32 tensors, totaling 29,879,761,760 bytes.
Utopia's completed artifact has 410 Q8_0 /1 BF16 /423 F32 tensors. Its size is
33,962,369,984 bytes. The [artifact inventory](preparation/quantized-artifacts.json) records completed
output sizes, hashes, verified persistent Library copies and unactivated profiles. These are file sizes, not measured GPU memory budgets. With sequential
execution and Karpo unchanged, the largest member's weight-file size is still
61.42 GB. These Q8 candidates reduce U/D storage and weight traffic; they do
not by themselves lower that largest-member budget or prove a speed benefit.
The quality-first target therefore does not require choosing Q8 merely to have
a quantized release.

Karpo remains unchanged because its BF16 container already holds values decoded
from the published four-bit checkpoint. Quantizing those again introduces
another weight approximation and does not restore W4A4 activation rounding.
The longer-term fidelity work is to retain the original packed weights and
calibrated activation behavior, using the existing NVFP4 CPU oracles. The
[quality plan](preparation/quantization-quality-plan.md) separates that work
from the first U/D Q8 comparison.

## Reuse the native offline tool

Gufo 0.41.0 has no general offline `gufo quantize` command. Its own conversion
workflow uses `llama-quantize`; using it for artifact preparation leaves Gufo
as the inference runtime. The already installed compute utility is pinned in
the audit and conversion receipts; no new quantizer implementation was added.

Two exact-version details matter:

- `--leave-output-tensor` protects only `output.weight`. Protect the dedicated
  head explicitly with `--tensor-type '^reax[.]readout[.]weight$=f32'`.
- In the installed quantizer revision, `--pure` bypasses manual tensor-type
  overrides. Do not combine it with the protected-head/control policy.

Use the [audited commands](preparation/quantization-runtime-audit.md), starting
with `--dry-run`, and retain the output inventory and hashes. The
[policy inspector](tools/inspect_quantization_policy.py) reuses Gufo's parser,
compares metadata/tokenizer/tensor layout, and verifies the trained head's raw
bytes. The standalone C++ probes independently use the actual native binders.
A separate probe uses Gufo's own CPU dequantizer on sampled trained rows. Its
weight-error statistics do not bound answer changes or establish model quality.
The latest package build receipt is
[`native-quantization-package-build.json`](evidence/native-quantization-package-build.json);
the earlier receipt records the original reference-only build.

The installed Q8_0 encoder ignores importance weights, so an imatrix does not
change this candidate's encoding. Lower-bit experiments should follow measured
Q8 and reference comparisons. A stock causal language-model imatrix pass does
not establish the extension's decision masks, branch positions or feature
ordering. A later collector must preserve those contracts and use held-out
requests to evaluate its resulting quantization.

No GPU run is queued. Use the existing [manual qualification procedure](preparation/GPU-QUALIFICATION.md)
when ownership is released, selecting the matching built package, profile and
served model ID. Compare native component probabilities before ensemble/task
scores; then measure memory, unload/reload and latency. Use the same storage
and staging policy for every contender, and report loading separately from
steady execution with cold/warm conditions stated. CPU artifact validation
and compilation establish none of those GPU or quality properties.

The [Hugging Face release conditions](preparation/HUGGING-FACE-RELEASE.md)
record the evidence needed before choosing and publishing a package. No Hub
repository or upload has been created; producing these files does not establish
that Q8 is the best configuration for the machine.
