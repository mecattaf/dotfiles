# REAX 1.4 on a single Strix Halo

Tom's target is the complete REAX 1.4 decision ensemble on the 128 GB
strix-coordinator, implemented natively in Gufo. Latency is not a reason to
drop ensemble members. This preparation does not activate a service or change
the existing D3 and Qwen routes. GPU ownership remains with the ongoing work.

## The model and the available evidence

REAX 1.4 combines three independent distributions with equal weights:

| Part | Checkpoint | Shipped weights | Release execution |
|---|---|---|---|
| Utopia | utopia-r2-v1, Gemma 4 31B lineage | BF16 | Rowwise FP8 |
| Karpo | karpo-decision-31B-NVFP4 | NVFP4 | NVFP4 weights and activations |
| D3 | d3-ultra, Qwen 27B lineage | BF16 | FP8 |

The immutable release is
[`decisionmodels/REAX-1.4@5fe7ccea`](https://huggingface.co/decisionmodels/REAX-1.4/tree/5fe7ccea482bc7d63c65296eae1df5763ce04564),
with REAX Engine
[`2cccfee650459a3f49fdf33cef1080ac12ac55f6`](https://github.com/reaxlabs/reax-engine/tree/2cccfee650459a3f49fdf33cef1080ac12ac55f6).
The source engine, configurations and notices are included in the model release.
The scoped acquisition manifest pins 280 files and 135,270,054,775 bytes.

The observed Decision Index 0.4 data, generated December 6, ranks REAX tied
first on Full (74.78) and fifth on public (75.63). These are different scores.
The board reports its own private evaluation using the published quantized
configuration, with 99.85% decision agreement on 831 verification rows.
Exact evidence, revision and asset hashes are retained in
[`leaderboard-evidence.json`](../pkgs/gufo-extensions/reax/preparation/leaderboard-evidence.json).
This establishes the model choice; it does not establish a native port's score.

The deployed D3 appliance is `vllm-srun`, Semantic Router's dedicated native
worker. Its old qualification proves functional Choice/Noul/Score behavior,
memory and model swapping on this hardware. It is not a Decision Index result
or reference-logit parity proof. See [the retained deployment record](d3-decision-runtime.md).
The release's D3 shard/readout/tokenizer/config hashes match the existing
Library artifact; three small runtime/documentation files differ.

## Reuse the demonstrated implementations

Gufo is pinned by dotfiles to
`06aea4c2a05a199eb053e10a14ec6ee4b858673f` (0.41.0).
Its public `DecisionRunner` and `Registry::AddDecisionProvider` already supply
the native `gufo decide`, `gufo serve decision` and `/v1/systemone` contract.
A new serving framework is unnecessary.

The Perplexity extension at
[`ec304ff66d123e4a65353a1046555012a98ecbcf`](https://github.com/ConjunctionCreature/pplx-decider-gufo-extension/tree/ec304ff66d123e4a65353a1046555012a98ecbcf)
is the principal D3 donor. Its 27B geometry matches D3's backbone. Its NOTICE
identifies two explicit reuse chains:

- Gufo `f81a286`: 16-bit projection kernels and the vision encoder/input/GEMM
  files. The half projection copy adapts internal kernels rather than claiming
  they are stable extension APIs.
- DiffusionGemma `8941b24`: the tiled two-way attention kernel. Online softmax
  avoids materializing a quadratic attention-score tensor.

The extension adds its own weight checks, decision prompts, readout, isolated
question masks, native runner and provider. Those model-specific decisions
must be checked against REAX's source before reusing them. Its Perplexity
prompt and output-layer layout are not REAX's D3 contract. Preserve the MIT
copyright and licence notices with every copied implementation.

The [Gemma 4 extension](https://github.com/franzmoca/gemma4-gufo-extension)
provides the other backbone donor. Its normalization, per-layer geometry,
rotary positions and projections are useful for both Utopia and Karpo.
The precise donor revision and review status must accompany each adaptation.
The ordinary causal text runner does not establish decision attention parity.
Karpo global attention is bidirectional within shared/own-branch visibility;
its local sliding attention remains causal with a 1,024-position window.

Read the executable source when descriptions disagree: `engine/setups.py`
mentions repeated D3 layer blocks, but the pinned native backend and shipped
runtime execute the 64 layers once. The port follows that execution and retains
the discrepancy as evidence.

## Correctness and memory strategy

Start with sequential member execution and probability accumulation. The
three backbones do not fit together in BF16. One member at a time avoids that
requirement while preserving all three members' contribution. Layer buffers,
activations and allocator behavior still require measurement.

Use Utopia/D3's original BF16 weight values and a clearly labelled Karpo
NVFP4-dequantized BF16 weight path as numerical baselines. The donated
executors include FP16 intermediate/KV paths, so the profile is explicitly
`sequential-16bit-reference`, not a claim of pure BF16 computation.
This Karpo path is W4A16: it preserves the quantized
weight values but not the released W4A4 activation rounding. It is neither the
original BF16 Karpo checkpoint nor an established reproduction of Blackwell
arithmetic. Qualify activation quantization and faster AMD weight formats
against the baseline and the official implementation separately.

The essential boundaries are:

1. Exact prompt bytes, token IDs, question order, branch positions and masks.
2. Weight mapping, normalization, rotary positions and component hidden states.
3. Trained FP32 readouts, soft caps where applicable and calibration.
4. Per-option probabilities, then the equal-weight probability mixture.
5. Independent task quality, request coverage, latency and measured memory.

REAX's released API supports text Choice/Noul/Score. The existing D3 appliance's
Box/Track capability remains separate. REAX can use fewer members when a
member rejects the entire request during planning, notably beyond the two
Gemma members' 32,768-token limit. Supporting weights are then renormalized
and coverage is reported as partial. Inputs are never silently truncated.
Runtime failures propagate; they must not silently turn into a smaller ensemble.

## Prepared code and validation

[`pkgs/gufo-extensions/reax`](../pkgs/gufo-extensions/reax/README.md) contains
the native three-member provider and [build instructions](../pkgs/gufo-extensions/reax/BUILD.md).
The reproducible Nix package builds the shared extension against the cached
Gufo 0.41.0 executable's own SDK through upstream `withExtensionModules`.
The complete 22 MB module linked and loaded under CPU runtime isolation;
diagnostics report extension API 0.3.76, the matching executable build ID and
the available native provider. All 94 compiled-source and retained-licence input hashes match
the immutable packaged source. This establishes integration, not GPU correctness.

The C++ decision core was compiled on compute against the pinned Gufo SDK.
Its probability mixture and answer extraction matched the untouched,
torch-free upstream core over 160 cases, with maximum absolute error
8.881784197001252e-16. These tests exercise supplied probabilities; they do
not execute any backbone.

Native token/layout comparisons cover twelve expanded cases per backbone,
including numeric JSON, large integers, Unicode and literal special tokens.
The Python-compatible JSON renderer matched 5,008 cases. Gemma's virtual
branch ranges match the original segmented masks across multiple nonlinear
attention layers. A six-case independent regression now binds sidecar code
order to the trained head; valid code/ID pairs permuted together are refused.
Gemma execution retains the same validated file mapping through `Run`.

The D3 reference's state-boundary string search can match text inside its
question header. The native renderer fixes that adversarial case structurally;
the fixture retains both boundaries as a deliberate fidelity exception.
Ordinary prompt bytes, tokens and boundaries match the reference.

[`tests/reax-decision`](../tests/reax-decision/README.md) freezes 12 public
BANKING77 examples with all 77 options and three exact historical D3 requests.
Only the labelled public examples have quality scores. The evaluator retains
raw errors and counts missing/invalid labelled answers as wrong. This small
set is a smoke comparison; the full official public suite remains the broader
quality test. Private Full scores cannot be reproduced from public fixtures.

All 280 pinned release files (135,270,054,775 bytes) were acquired through
the existing NAS `library-fetch` scoped-manifest support. Eleven previously
verified D3 shards were reflinked, preserving separate file identities and
avoiding a second download. New files passed the native fetch's SHA-256
check; the complete candidate set is present at its declared sizes.
All three native derivatives are complete and independently archived after
full-copy SHA256 verification: D3 is 51.27 GB and Utopia/Karpo are 61.42 GB
each (decimal sizes). The actual native D3 and Gemma weight binders accept all
three artifacts without GPU allocation. Verification preserves every FP32
readout value, required geometry, proportional RoPE factors, and sampled
converted backbone values. The [artifact inventory](../pkgs/gufo-extensions/reax/preparation/derived-artifacts.json)
records exact bytes, hashes and persistent Library paths. An
[unactivated native profile](../pkgs/gufo-extensions/reax/preparation/library-native-benchmark.json)
uses those paths, while the compute-local profile uses staged `/tmp` files.

The [official-source CPU references](../pkgs/gufo-extensions/reax/preparation/reference/README.md)
pass 23 checks twice with byte-identical JSON and an external 44-tensor fixture.
They cover released D3/Gemma head geometries, RMS/RoPE, masks, recurrence,
convolution, real FP32 heads and complete tiny random official stacks.
They do not load complete trained backbones. The D3 comparison records the
converter's grouped-to-tiled value-head permutation and state-axis transpose;
those bridges are required when comparing native GPU traces.

A separate [NVFP4 activation primitive](../pkgs/gufo-extensions/reax/preparation/nvfp4/README.md)
passes 32 CPU golden cases (28,256 BF16 inputs), including exact code, scale
and decoded-value bits. Its gfx1151 HIP object compiles under strict math.
It is not connected to inference and has not run on the GPU. This prepares
the harder arithmetic-fidelity step without mislabelling W4A16 as W4A4.

No weights belong in Git or the Nix store. Borrow/stage explicitly; credentials
remain on NAS. The preparation manifest is not imported into production wanted
sets. Compilation and expensive conversion run on strix-coordinator.

The existing shared lock is `/var/tmp/gufo-unlimited-svg/gpu.lock` on compute.
The benchmark controller must hold its existing inode for the worker's entire
loading/inference/unloading lifetime. The evaluator accepts that inherited
descriptor; it must not acquire an independent lock against its own controller.
Runtime-sensitive tests use the target's `runtime-test`; GPU tests additionally
require its explicit render-device option. Nothing here queues a GPU run. The [manual qualification recipe](../pkgs/gufo-extensions/reax/preparation/GPU-QUALIFICATION.md)
uses the verified native CLI and keeps the worker/client inside the same
isolated shell; outer lock descriptors do not survive bubblewrap by default.


## Additional quantization preparation

The [quantization record](../pkgs/gufo-extensions/reax/QUANTIZATION.md) separates
published exact-checkpoint quants, provider kernel coverage and protected native
candidate policies. The Perplexity 27B donor uses Q8_0 with a BF16 vocabulary
head; our trained 255-row REAX heads stay exact FP32. Dedicated overrides are
required because the native quantizer's output-head options match only
`output.weight`, and its installed `--pure` bypasses manual overrides.

The new native package builds and CPU-loads with explicit reference, D3-Q8 and
Utopia+D3-Q8 modes. Reference guards remain unchanged; each candidate requires
its exact per-tensor types. Karpo remains the published NVFP4 values decoded to
BF16, avoiding another weight approximation in this first comparison.
The [current build receipt](../pkgs/gufo-extensions/reax/evidence/native-quantization-package-build.json)
binds all 94 module inputs; the earlier receipt is the original reference-only
build. No GPU arithmetic or decision quality is qualified by these CPU results.
