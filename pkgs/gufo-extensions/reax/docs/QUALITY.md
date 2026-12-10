# Quality and measurements (DRAFT, fast-track, built on measured evidence only)

Status: draft. Every figure below was measured and cites a file in `docs/artifacts/`. A
`[PENDING Q45]` or `[PENDING Q7]` marker is a slot for a number that the qualified resident
build has not yet produced; no estimate stands in its place. The release is not described as
qualified until every marker is replaced or moved into section 6.

Platform of all measurements: AMD Strix Halo (gfx1151), 128 GB unified memory, Linux x86-64,
Gufo 0.41.0 (API 0.3.76). Reference for "published": the official REAX-1.4 run
`decisionmodels/REAX-1.4-decision-index` revision `2dcfac7b` (see `s2-token-parity.json`).

Terms. T1: native 16-bit versus the official Torch code on the same GPU (diagnostic). T2: native
versus the published release outputs, per member and mixed (headline). T3: Q8_0 candidate versus the
native 16-bit reference. A unit is one question distribution. A flip is an argmax disagreement.
Wilson intervals are 95% and come from `tests/reax-decision/stats.py` (same function as
`compare.py`).

Bounds as fixed by the qualification plan (never loosened here):

| Preset | Bound |
| --- | --- |
| T1 per member | mean abs dp <= 0.003, p99 <= 0.03, max <= 0.12, at most 1 flip and only at published margin < 0.10 |
| T2 per member | mean abs dp <= 0.005 (Utopia, D3) or 0.010 (Karpo); flip rate <= 1.5% |
| T2 mixed | argmax agreement >= 99.0%, mean abs dp <= 0.004 |
| T3 | mean <= 0.002, max <= 0.08, flip rate <= 0.5%, mixed agreement >= 99.5% |

## 1. Install and build

| Check | Result | Receipt |
| --- | --- | --- |
| Install by URL into an empty store | [PENDING Q7] | `docs/artifacts/install-verification-0.1.0.json` (not yet written) |
| Offline install (no network) | [PENDING Q7] | same |
| CPU tests, `ctest -L reax -LE gpu` | [PENDING Q7] | same |
| GPU smoke test | [PENDING Q7] | same |
| Offline model install from a pre-seeded cache | [PENDING Q7] | same |

`release/verify_release.sh` performs these steps; its dry run on the current head is in
`evidence/release/c67p-dry-run.log` (not shipped in the extension repository).

## 2. Token parity and the official mix

| Check | Result | Receipt |
| --- | --- | --- |
| Token counts, native vs official, 2,878 rows | Karpo 2,878/2,878 and Utopia 2,878/2,878 (2 of them agree on "unsupported"); D3 2,875/2,878, the 3 misses are one token each (see below) | `s2-token-parity.json` |
| Official mix replay, native `Mix`/`Answer` vs published responses | 140,620 rows, 323,259 questions, 0 mismatches, 403 partial-coverage rows included, max abs probability error 1.1e-16 (limit 1e-9) | `s3-official-mix-replay.json` |
| Python port vs native core, 160 random cases | max error 8.9e-16 | `s3-official-mix-replay.json` |

The three D3 misses are rows `candidates-v3:57:11778`, `40:iSarcasmEval-A-Ar:...:126` and `...:1259`
(official 409/143/155 tokens, native 408/142/154). The evidence points to the tokenizer stack of
the published run, not to a native defect; this is an observation from the receipt and not a proof.

## 3. Agreement with the reference on the P-set (88 units from 40 published rows; 99 units for T1)

P-set: 44 rows, 40 with published outputs. Member precision in this run: Utopia and D3 BF16,
Karpo NVFP4 decoded to BF16 (W4A16). This is not the shipping precision for Utopia and D3 (see
section 4) and not the release's W4A4 for Karpo.

| Member | T1 vs Torch (mean / p99 / max / flips) | T2 vs published (mean / max / flips) | Receipt |
| --- | --- | --- | --- |
| D3-Ultra | 0.000167 / 0.0040 / 0.0134 / 0 (per-row Torch); 0.000206 / 0.0048 / 0.0191 / 0 (state-once Torch). Bound 0.003 and within 2x the Torch noise floor + 0.001 = 0.001488: pass | 0.001104 / 0.118 / 0 | `g2-component-parity.json`, `g1-torch-references.json` |
| Karpo | vs Torch W4A16: 0.000443 / 0.0094 / 0.0922 / 0: pass | 0.001655 / 0.201 / 1 of 88 (1.14%, Wilson 0.20-6.2%) | `g2-component-parity.json`, `g1k-karpo-reference.json` |
| Utopia | not evaluated: the Torch BF16 Utopia reference could not load within the host memory guard | 0.001116 / 0.089 / 0 | `g2-component-parity.json`, `g1-torch-references.json` |
| Offline mixed | n/a | mean 0.001036 (limit 0.004: pass); agreement 87/88 = 98.86% (limit 99.0%: **MISS by one unit**) | `checkpoint-1.json` |

Torch noise floor for D3 (per-row vs state-once Torch, 99 units): mean 0.000244, p99 0.0060,
max 0.0231, 0 flips (`g1-torch-references.json`). The Torch D3 reference vs published: mean
0.001070 (per-row), 0.001116 (state-once), 0 flips, max 0.118 against the T1 max 0.12.

The one mixed disagreement is `GPQA-Diamond:test:50` (published margin 0.0705). The Torch W4A16
Karpo reference (`g1k-karpo-reference.json`) flips the same unit, so the flip belongs to W4A16
versus the release's W4A4 and not to the native code. The 99.0% bound is not adjusted. The mixed
resolution on 88 units is 1/88 = 1.14 points, so the P-set cannot show 99.0% attainable or not;
S-main below is the larger measurement. [PENDING Q45: Karpo packed W4A16 flip on the P-set and
whether W4A4 is built.]

Layer traces (`g2-component-parity.json`): D3 against Torch, max layer relative L2 0.0096 to 0.0135,
final-hidden cosine >= 0.99995; Karpo against Torch W4A16 0.016 to 0.031, cosine >= 0.99995.
Errors grow smoothly with depth; no single layer jumps.

## 4. S-main (first 344 rows, 1,538 units): shipping precision for Utopia and D3

Utopia and D3 quantized to Q8_0 at load, 16-bit activations as in the plan's resident
configuration, Gemma context 32,768 and D3 context 12,288. All 344 rows answered, no errors,
token counts equal official on 344/344 rows for both members (`g2b-smain-ship-candidate.json`).

| Member | mean abs dp (T2 bound 0.005) | p99 | max | flips (rate, Wilson 95%; bound 1.5%) | max flip published margin |
| --- | --- | --- | --- | --- | --- |
| D3 Q8_0 | 0.00336 | 0.0603 | 0.366 | 9 (0.59%, 0.31-1.11%) | 0.053 |
| Utopia Q8_0 | 0.00282 | 0.0417 | 0.237 | 6 (0.39%, 0.18-0.85%) | 0.079 |
| Karpo | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] |
| Mixed agreement (bound 99.0%) | [PENDING Q45] | | | | |

All 15 flips sit at published margins below 0.08. Both members pass T2 per part. The result files
also contain a "mixed" scope in which one member alone is compared with the published mix; it is
not the ensemble, and its failing verdict in those files must not be read as one.

Not yet measured, with the slot kept: T3 for Q8_0 against the BF16 reference on the P-set
[PENDING Q6/Q45]; S-main rows 345-860 (2,079 units), M (66 units) and L (164 units)
[PENDING Q45 where scheduled]; BF16 versus Q8_0 per-unit differences on S-main [not planned].

### Precision matrix (cell = source or status)

| Row | P-set 88 units | S-main 344 rows 1,538 units | S-main 345-860 | M 66 units | L 164 units |
| --- | --- | --- | --- | --- | --- |
| Utopia Q8_0 | BF16 only (section 3); Q8_0 P-set [PENDING Q45] | measured (section 4) | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] |
| D3 Q8_0 | BF16 only (section 3); Q8_0 P-set [PENDING Q45] | measured (section 4) | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] |
| Karpo packed W4A16 | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] |
| Karpo W4A4 | not built | not built | not built | not built | not built |
| Shipped ensemble (resident) | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] | [PENDING Q45] |

## 5. Loaders, memory and speed measured so far

Loaders (`l1-gemma-loaders.json`, `l2-d3-loader.json`): the extension reads the official release
part files; no converted weights are used.

- Utopia, Q8_0 at load: all 834 tensors byte-identical to the qualified Q8_0 GGUF manifest.
  Quantizer self-test: 749,294,934 rounding cases and 2,000,000 FP16 scale cases, 0 mismatches.
- Karpo, NVFP4 verbatim: 834/834 tensors match the dequantised manifest after host decode; the
  410 projections also match the O2 converter hashes (`o2-karpo-converter-equivalence.json`,
  29,286,727,680 values bit-identical).
- D3: 851/851 tensors match the qualified GGUF by SHA-256 (the conservative Q8_0 map). One finding:
  the converter's `ssm_a = -exp(A_log)` uses Torch's Sleef `expf`, and glibc `expf` differs on 223
  of 2,304 values; the loader reproduces Torch exactly.
- Tokenizers built from `tokenizer.json` equal the vocab-only GGUF tokenizers, 2,878/2,878 rows for
  each Gemma member; D3 as in section 2.
- Cold materialize: Utopia 405.6 s from network storage (link-bound, 31.1 GB), about 18.4 s from
  local NVMe (extrapolated from a measured 9-layer subset: 2.78 s cold for 4.70 GB); D3 456.6 s from
  network storage, 8.2 s warm on 16 threads. Peak RSS under 0.8 GiB for each.

Pass memory and bitwise equality on the development branches (not yet integrated into the
resident build; `e1-gemma-pass.json`, `e3-d3-workspace.json`, `e2-nvfp4-gemm.json`):

- Gemma pass (Utopia Q8 and Karpo): P-set part probabilities 44/44 bitwise equal to the as-built
  path; a process grown from 8,192 to 32,768 tokens uploads weights once and stays bitwise equal
  (21/21 against as-built). Pass memory at 32,768 tokens: 9.291 GiB, against 45.46 GiB as-built.
  Steady request time at 8,192 tokens: Utopia Q8 3.848 s against 3.828 s as-built (same job).
  Karpo 3.993 s against 3.782 s (G2): 5.6% slower; the bound in the plan was 3.99 s.
- D3 pass: 44/44 P-set rows bitwise equal to as-built; steady request 2.2011 s against 2.2653 s
  as-built in the same job; `PassBytes(8192)` 2.3657 GiB against 2.3789 GiB measured transient
  (0.555% deviation). Weights resident 29.86 GB.
- Karpo packed NVFP4 GEMM (W4A16): 410/410 projections decode identically to O2; 189 GPU shapes
  bitwise 0 mismatches; kernel 0.69x to 0.94x of the Q8_0 half-GEMM in TFLOPS at 4,096 rows, and
  1.29x faster than the F16 route it replaces while holding 17.99 GiB instead of about 61 GiB.

Speed on the reference path (BF16 per member, resident, P-set, 8,192 context; `g2-component-parity.json`):
D3 2.37 s per request (956 official tokens/s), Utopia 3.80 s, Karpo 3.78 s. S-main (Q8_0, 344 rows,
`g2b-smain-ship-candidate.json`): D3 3.46 s mean per request (median 1.23 s, 4,037 official
tokens/s); Utopia 22.34 s mean (median 1.26 s, 71 official tokens/s). Utopia's cost follows tokens
times questions: 20 rows with 32 to 43 questions take 70% of its wall time. Gemma shared-prefix
reuse (R4) targets exactly these rows.

| Quantity of the release | Value |
| --- | --- |
| Resident memory with three members loaded (idle) | [PENDING Q45] |
| Peak memory during the longest admitted request | [PENDING Q45] |
| Request latency by length, resident ensemble | [PENDING Q45] |
| Ensemble latency on S-main with R4 | [PENDING Q45] |
| Load time, three members, cold and warm | [PENDING Q45] |
| Maximum admitted context per member | [PENDING Q45] |
| Admission refusal behaviour | [PENDING Q45] |

## 6. Not verified

- Mixed agreement on S-main and on the M and L strata (needs Karpo; [PENDING Q45]).
- Utopia T1 against Torch (the Torch Utopia reference did not load within the host memory guard).
- Karpo as W4A4 (the release arithmetic): not built. Karpo ships as W4A16; its P-set flip
  `GPQA-Diamond:test:50` follows from this and is reproduced by the Torch W4A16 reference.
- FP8 for Utopia and D3: not measured, not shipped.
- BF16 reference runs on S-main; T3 anywhere beyond the P-set.
- Capacity invariance (the same input at two pass capacities) for the full resident engine
  beyond the bitwise checks of section 5.
- The P-set is 44 rows (40 published); its mixed resolution is 1/88.
- No human or task labels: all comparisons are against the published model outputs, not ground truth.
- D3 at 100,000 tokens: one admission attempt only [PENDING Q45]. The serving path is exercised with
  15 fixtures, not under load.
- The embedding tables of Utopia and Karpo were not compared byte for byte; no copy is shared.
- Install by URL, offline install, offline model install and the GPU tests on the tagged tree
  [PENDING Q7].
- Traced requests were run in a separate process and not compared with the untraced pass.
