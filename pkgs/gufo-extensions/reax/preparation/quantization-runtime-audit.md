# Quantization and native runtime audit

Source audit on 2026-12-10; the audit itself used no GPU, builds, model inference
or service changes. A subsequent development CPU payload probe and its build
are recorded separately in `evidence/native-quantization-payload-probe-build.json`.
The coordinator's installed quantizer help/version identification
was inspected through `runtime-test`. The orchestrator owns conversion runs,
artifact verification and integration builds; those receipts are separate.

## The available offline tool

Pinned Gufo 0.41.0 (`06aea4c2a05a199eb053e10a14ec6ee4b858673f`) has no
general offline `gufo quantize` command. Its exact
[command dispatcher](https://github.com/gufo-org/gufo/blob/06aea4c2a05a199eb053e10a14ec6ee4b858673f/src/cli/dispatch/src/dispatch.rs#L97)
and [CLI catalogue](https://github.com/gufo-org/gufo/blob/06aea4c2a05a199eb053e10a14ec6ee4b858673f/docs/cli.md)
contain inference, model management and evaluation commands. Internal kernels
named `Quantize` prepare activations or model-specific derived weights; they
are not an offline artifact conversion API. Gufo's own
[DFlash converter documentation](https://github.com/gufo-org/gufo/blob/06aea4c2a05a199eb053e10a14ec6ee4b858673f/tools/models/qwen4_35b_a3b/convert_dflash2.py#L18)
explicitly uses `llama-quantize` after BF16 conversion. Its Python GGUF helper
provides metadata and **dequantization**, not an equivalent weight quantizer.
Using that offline utility leaves Gufo as the inference runtime.

The coordinator already provides:

```text
/nix/store/nqy6hvh02zbcm1yy410hgk7qzmy2r0pk-llama-cpp-rocm-gfx1151-9925/bin/llama-quantize
build 9925, ed8c26150e6b0ed6e2635cab75ace5ed121482ca
```

The companion `llama-cli --version` identifies the same immutable Nix package.
`llama-quantize --version` is not a supported option and prints usage; do not
treat that as successful version output. Its actual `--help` was inspected.
The retained REAX converter uses a different, newer source pin,
`1579b02545274244eb159d204218d8dfab37baf0`; compatible filenames do not establish
identical quantizer behavior. Source for both revisions was read. The Nix
derivation identifies its source path, but that source output is absent on
compute; the exact installed commit's public source was fetched for this audit.

Key installed-tool semantics, from
[`llama-quant.cpp`](https://github.com/ggml-org/llama.cpp/blob/ed8c26150e6b0ed6e2635cab75ace5ed121482ca/src/llama-quant.cpp#L662)
and its [CLI parser](https://github.com/ggml-org/llama.cpp/blob/ed8c26150e6b0ed6e2635cab75ace5ed121482ca/tools/quantize/quantize.cpp):

| Option/behavior | Exact implication |
|---|---|
| `--tensor-type REGEX=TYPE` | C++ `regex_search`, first matching override wins. Anchor exact names. |
| `--pure` | On **installed ed8c261**, disables the entire manual override branch. Do not combine with protected-head/GDN overrides. The newer converter-pin implementation differs. |
| `--token-embedding-type bf16` | Dedicated embedding override is processed before mixture/manual rules. |
| `--leave-output-tensor`, `--output-tensor-type` | Match `output.weight` only. Neither protects `reax.readout.weight`. |
| `--include-weights`, `--exclude-weights` | Select where supplied importance data is applied; they do not exclude tensors from quantization. |
| `--imatrix FILE` | Consumes an external importance artifact; it does not collect calibration. |
| `--allow-requantize` | Permits low-bit input requantization. Omit for candidates made from retained BF16/F32 references. |
| `--dry-run` | Computes per-tensor types/sizes without loading or quantizing payloads. |
| `Q4_K`, `Q5_K` | Aliases for mixed `Q4_K_M`, `Q5_K_M` recipes, not promises that every matrix has that storage type. |
| Metadata | Copies original key/value records, then changes file type/quantization version and split records. Explicit overrides can change further keys. Verify all trained metadata afterward. |

The quantizer enumerates the input GGUF tensor map, loads architecture
hyperparameters and applies name/category rules; it does not instantiate the
inference tensor graph. Thus the custom REAX head survives as an ordinary
tensor, but would be quantized as an eligible 2D `.weight` without its explicit
F32 override. Existing F32 vectors/norms and SSM convolution remain untouched
under the source's eligibility rules. Do not assume an override can force a
previously ineligible tensor into a different format: eligibility is checked
first.

## What the PPLX donor actually shipped

The reviewed extension pin is
`ec304ff66d123e4a65353a1046555012a98ecbcf`. Its
[README](https://github.com/ConjunctionCreature/pplx-decider-gufo-extension/blob/ec304ff66d123e4a65353a1046555012a98ecbcf/README.md#L143)
and pinned [model card](https://huggingface.co/ConjunctionCreature/pplx-decider-v1.3-GGUF/blob/c93cf1b743089e85217a285f80a623a5e76548ee/README.md)
say conversion from original Perplexity weights to Q8_0 layers with a BF16
output. They do **not** publish the exact historical conversion command or
converter script. No guessed reconstruction is claimed as that history.

The artifact pinned in `models.lock.json` is revision
`c93cf1b743089e85217a285f80a623a5e76548ee`, size29,787,702,208 bytes,
SHA256 `007a033ade4bfdbf86800671b07bc28fbeaa51f5e921c6a4aee5258bec5d1fca`.
A bounded HTTP Range fetched only its first16MiB; its complete GGUF header
ended at10,996,660 bytes. The header independently establishes:

| PPLX 27B tensor class | Published storage |
|---|---|
| `output.weight`, full `[248320,5120]` vocabulary head | BF16; the sole BF16 tensor |
| `token_embd.weight` | Q8_0 |
| Attention/MLP matrices, recurrent QKV/gate | Q8_0 |
| `ssm_alpha.weight`, `ssm_beta.weight`, `ssm_out.weight` | Q8_0 |
| Norms, convolution, state-rate scalars | F32 |
| Total |851 tensors:497 Q8_0,353 F32,1 BF16 |

Its [native engine](https://github.com/ConjunctionCreature/pplx-decider-gufo-extension/blob/ec304ff66d123e4a65353a1046555012a98ecbcf/src/engine.hip)
requires that BF16 output table and reads only requested answer-code rows.
Its [projection implementation](https://github.com/ConjunctionCreature/pplx-decider-gufo-extension/blob/ec304ff66d123e4a65353a1046555012a98ecbcf/src/half.hip#L476)
accepts Q8_0/Q4_K/Q5_K/Q6_K/BF16; weights decode to FP16, inputs use FP16 and
products accumulate F32. Quantized `ssm_out` deliberately selects a separate
Q8_1-activation multiply after recurrent normalization/gating. BF16 `ssm_out`
selects FP16 activations. Therefore changing that tensor is not solely a
storage-size change. Only the Q8_0-bf16out files have the donor's published
[quality checks](https://github.com/ConjunctionCreature/pplx-decider-gufo-extension/blob/ec304ff66d123e4a65353a1046555012a98ecbcf/docs/QUALITY.md);
Q4/Q5/Q6 kernel acceptance is not a REAX quality result.

REAX D3 differs at the head: its trained255-row **F32**
`reax.readout.weight` replaces the unused vocabulary LM output. Preserve this
actual trained head rather than copying PPLX's BF16-head choice by name.

## Runtime format coverage is provider-specific

The exact Gemma donor is
`a71716a9d739a000157202b603dd337272265db5`. Its
[`ModelWeights::Bind`](https://github.com/franzmoca/gemma4-gufo-extension/blob/a71716a9d739a000157202b603dd337272265db5/weights.cpp#L46)
uses separate type allowlists:

| Tensor use | Donor allowlist |
|---|---|
| Dense projections |Q8_0,Q4_0,Q5_0,Q4_K,Q5_K,Q6_K,F16,BF16 |
| Embedding/tied vocabulary head |BF16,Q8_0,Q4_0,Q4_K,Q5_K,Q6_K |
| Norms/control vectors |F32 |
| Routed gate/up experts |Q4_0,Q4_K,Q5_K,Q6_K,Q8_0,F16,BF16 |
| Routed down experts |Q4_0,Q5_0,Q5_1,Q8_0,F16,BF16 |

The expert rows explain why a globally named quantization recipe is not a
universal allowlist; REAX's two Gemma members are dense, not expert models.
NVFP4, MXFP4 and IQ formats are not in these Gemma allowlists. Gufo's generic
GGUF enum or another provider's NVFP4 decoder does not extend this backend.

The copied [device upload](../src/gemma/donor/hip/device_model.cpp) converts
BF16 dense projections to F16 in place, checks overflow and retains quantized
weights packed. Dense models whose every projection has a binary16 prefill
kernel select binary16 prefill. Q8_0 and supported K quants decode inside
WMMA kernels. Other mixtures may select the Q8_1-activation prefill route;
decode/small-batch dispatch also depends on format and shape. See copied
[`Executor::Project`](../src/gemma/donor/hip/executor.cpp) and
[`HalfPrefillFormat`](../src/gemma/donor/hip/device_model.hpp).
`PrefillWeights::kOff` disables additional prepacked weight copies; it does not
disable supported quantized projection kernels. The adapted decision backend
passes this native option and retains its bidirectional global/causal sliding
attention behavior.

Before this task, adapted D3 required BF16 on every named matrix; Gemma's
Member rejected every tensor outside F32/BF16 despite broader donor kernels.
Those were intentional precision guards, not missing decode implementations.
Simply deleting them would make provenance inaccurate and admit unqualified
mixtures. The authorized change adds explicit candidate policies with unchanged
reference defaults; no model arithmetic or attention kernel is changed.

## Exact initial candidate policies

| REAX tensor | D3 Q8 candidate | Utopia Q8 candidate |
|---|---|---|
| Input embedding |BF16 |BF16 |
| Trained255-row readout |F32 |F32 |
| Norms, RoPE factors, convolution, state-rate controls |Original F32 |Original F32 |
| `ssm_alpha`, `ssm_beta`, `ssm_out` matrices |BF16 |Not applicable |
| Remaining designated dense matrices |352 Q8_0 |410 Q8_0 |
| Complete expected counts |352 Q8_0,145 BF16,354 F32 |410 Q8_0,1 BF16,423 F32 |

D3's quantized reduction widths5120,6144,17408 are divisible by64, satisfying
its actual Q8_0 `HalfMultiply` alignment. Gemma projection widths5376,8192,
16384,21504 are divisible by256. Storage support does not establish numerical
parity. Integer Q8_0 is not the shipped FP8 rowwise/per-channel/per-token
arithmetic. Karpo remains the original NVFP4-dequantized BF16 reference for
these candidates; an eventual K integer quant is a further lossy derivative,
not recovery of shipped W4A4 behavior.

The new D3 `ArtifactPrecision` is explicit through Member and Engine. Candidate
mode requires the named352 matrices to be Q8_0 and protects all prior F32 and
BF16 controls, shape, release and trained-temperature checks. Gemma's shared
CPU policy requires all410 named projections Q8_0, BF16 embedding and F32
everywhere else, while retaining identity, complete donor binding, sidecar
ordering and head guards. Neither mode accepts mixed fallback types. Both
default to the previous reference contract. Profile/core labels are owned by
the orchestrator: `sequential-d3-q8_0-candidate` and the separate U+D candidate
must remain `qualified:false` and identify which members changed.

## Source-verified future CPU recipes

These are derived recipes for retained REAX artifacts, not the unpublished
historical PPLX command. They are **not executed by this audit lane**. Stage
inputs on compute, select an output filesystem with sufficient free space,
and retain source/output SHA256 plus per-tensor policy verification. Run with
the target's `runtime-test` without GPU devices. The final positional `2`
limits CPU quantization threads. Add `--dry-run` first to inspect the policy.

```bash
fleet-exec strix-coordinator --cwd /tmp/reax-model-prep -- \
  /home/tom/.local/bin/runtime-test -- \
  /nix/store/nqy6hvh02zbcm1yy410hgk7qzmy2r0pk-llama-cpp-rocm-gfx1151-9925/bin/llama-quantize \
  --token-embedding-type bf16 \
  --tensor-type '^reax[.]readout[.]weight$=f32' \
  --tensor-type '^blk[.][0-9]+[.]ssm_(alpha|beta|out)[.]weight$=bf16' \
  /mnt/library/weights/reax-d3u-native-reference/d3-ultra-BF16-f32readout.gguf \
  /absolute/output/d3-ultra-Q8_0-conservative-f32readout.gguf Q8_0 2

fleet-exec strix-coordinator --cwd /tmp/reax-model-prep -- \
  /home/tom/.local/bin/runtime-test -- \
  /nix/store/nqy6hvh02zbcm1yy410hgk7qzmy2r0pk-llama-cpp-rocm-gfx1151-9925/bin/llama-quantize \
  --token-embedding-type bf16 \
  --tensor-type '^reax[.]readout[.]weight$=f32' \
  /mnt/library/weights/reax-utopia-native-reference/utopia-BF16-f32readout.gguf \
  /absolute/output/utopia-Q8_0-f32readout.gguf Q8_0 2
```

Do not add `--pure`, pruning, metadata overrides or `--allow-requantize`.
Q8_0 needs no importance matrix. For lower bits, collecting activations through
a stock causal generative llama graph would change the decision attention and
readout contract; no native Gufo decision iMatrix collector exists here. Any
future calibration must respect actual templates, shared/branch masks, trained
heads and the preserved value-head permutation. Compare quantized candidates
first against the retained16bit native baseline, then separately against the
released reference; do not merge conversion drift with runtime drift.

CPU artifact checks can use the updated metadata probes:

```text
reax_d3_artifact_probe CANDIDATE.gguf --q8-candidate
reax_gemma_artifact_probe CANDIDATE.gguf decision_config.json --q8-candidate
```

The default probe modes still reject quantized candidates. GPU output quality,
peak memory and speed remain for the later locked qualification window.
