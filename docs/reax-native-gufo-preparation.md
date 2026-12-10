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

Use Utopia/D3 BF16 and a clearly labelled Karpo NVFP4-dequantized BF16 path
as numerical baselines. This Karpo path is W4A16: it preserves the quantized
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
the native preparation code. Its README and evidence identify which pieces
compile and which still need model execution. An offline probe or a compiled
member is not a qualified serving provider.

The C++ decision core was compiled on compute against the pinned Gufo SDK.
Its probability mixture and answer extraction matched the untouched,
torch-free upstream core over 160 cases, with maximum absolute error
8.881784197001252e-16. These tests exercise supplied probabilities; they do
not execute any backbone.

[`tests/reax-decision`](../tests/reax-decision/README.md) freezes 12 public
BANKING77 examples with all 77 options and three exact historical D3 requests.
Only the labelled public examples have quality scores. The evaluator retains
raw errors and counts missing/invalid labelled answers as wrong. This small
set is a smoke comparison; the full official public suite remains the broader
quality test. Private Full scores cannot be reproduced from public fixtures.

Acquisition uses the existing NAS `library-fetch` scoped-manifest support.
No weights belong in Git or the Nix store. Borrow/stage explicitly; credentials
remain on NAS. The preparation manifest is not imported into production wanted
sets. Compilation and expensive conversion run on strix-coordinator.

The existing shared lock is `/var/tmp/gufo-unlimited-svg/gpu.lock` on compute.
The benchmark controller must hold its existing inode for the worker's entire
loading/inference/unloading lifetime. The evaluator accepts that inherited
descriptor; it must not acquire an independent lock against its own controller.
Runtime-sensitive tests use the target's `runtime-test`; GPU tests additionally
require its explicit render-device option. Nothing here queues a GPU run.
