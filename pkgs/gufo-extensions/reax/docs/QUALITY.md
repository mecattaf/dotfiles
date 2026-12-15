# Quality and measurements

Status: release candidate for 0.1.0. Every figure below was measured and cites a file in
`docs/artifacts/` (copies of the evidence files; the raw per-row results stay outside Git, and no
benchmark text is stored). What was not measured is listed in section 6; nothing there is estimated.

Shipping configuration (the claim of record): the three members resident in one process on the
official release files, Utopia and D3-Ultra quantized to Q8_0 at load, Karpo packed NVFP4 with
16-bit activations (W4A16), Gemma shared-prefix reuse ON, Gemma context 32,768, D3 context 12,288.
The headline T2 result is section 4, measured on exactly this configuration.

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

Taken on the exported release tree (commit named in the receipt), Gufo 0.41.0 on the compute host,
by `release/verify_release.sh` (kept in the development repository, not in this one) and the GPU kit.

| Check | Result | Receipt |
| --- | --- | --- |
| Release lint (no host paths, no host or account names, SPDX on every source) | pass | `install-verification-0.1.0.json` (S1) |
| Install by URL (a command-scoped redirect to a local bare remote) into an empty store, REAX_DEV off | pass; provider `reax14` available; installed digest equals the registry digest of the same tree | same (S4, S5) |
| Offline install from the clean clone (no network namespace), clone left unchanged | pass | same (S6) |
| CPU tests, `ctest -L reax -LE gpu`, built from the exported tree inside a Gufo 0.41.0 tree | 12 of 12 pass | same (S7) |
| Offline model install from a pre-seeded cache of the staged official release | pass; files hard-linked, not copied | same (S8) |
| Registry tools on a local clone of the registry with the entry added: `index`, `check`, `verify reax` | pass | same (S9) |
| GPU smoke test `reax.gpu.smoke` from the release build, and exit 77 without a model root | pass (55 s); 77 without the root | `rc-gpu-check.json` |
| `gufo serve decision` from the installed release module, 4 requests (one repeated) | ready in 46 s; all four answers bitwise equal to `gufo decide` on the same rows; the repeat did not reload | `rc-gpu-check.json` |

The model-install step needed 37 small non-weight files (images, `.gitattributes`, evaluation
YAML) that the staged copy lacked; they were fetched read-only from the pinned revision of the
Hugging Face repository and each matched `models.lock.json` by size and SHA-256. Compiler
warnings from the install: 26 (CUDA-compat pragma, two unused functions, one maybe-uninitialised
variable), none are errors.

Release candidate against the qualified build: the release module (REAX_DEV off, built by
`gufo extension install` from the exported tree) answered the 12 P-set rows (context 8,192) and
8 heavy S-main rows (context 32,768) bitwise equal, answers and probabilities, to the
development module that Q46 measured (`rc-gpu-check.json`; V1's own check of the freeze
candidate, `v1-gpu-check.json`, is bitwise equal to the same references). The
fused NVFP4 GeGLU for Karpo that entered with V1 changes no value.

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
S-main below is the larger measurement. The packed Karpo path of the shipped build reproduces the
same W4A16 flip on `GPQA-Diamond:test:50` (section 4, Karpo flips). W4A4 is not built.

Layer traces (`g2-component-parity.json`): D3 against Torch, max layer relative L2 0.0096 to 0.0135,
final-hidden cosine >= 0.99995; Karpo against Torch W4A16 0.016 to 0.031, cosine >= 0.99995.
Errors grow smoothly with depth; no single layer jumps.

## 4. S-main (first 344 rows, 1,538 units): the shipping configuration against the published run

Claim of record (package Q46): the integrated resident ensemble in the shipping configuration
(release directory, one process, Gemma shared-prefix reuse ON, context 32,768) answered all 344
rows with no error. Token counts equal the official on 344/344 rows for every member, and
coverage is "all" on every row as in the published run (`q46-shipping-smain.json`).

| Member | mean abs dp (T2 bound) | p99 | max | flips (rate, Wilson 95%; bound 1.5%) | max flip published margin |
| --- | --- | --- | --- | --- | --- |
| Utopia Q8_0 | 0.00282 (0.005) pass | 0.0421 | 0.237 | 6 (0.39%, 0.18-0.85%) pass | 0.079 |
| D3-Ultra Q8_0 | 0.00336 (0.005) pass | 0.0602 | 0.366 | 9 (0.59%, 0.31-1.11%) pass | 0.053 |
| Karpo packed W4A16 | 0.00440 (0.010) pass | 0.0796 | 0.312 | 14 (0.91%, 0.54-1.52%) pass | 0.404 |
| Mixed answer (equal weights) | 0.00249 (0.004) pass | 0.0395 | 0.118 | 8 flips of 1,538: agreement 99.48%, Wilson 98.98-99.74% (bound 99.0%) pass | 0.069 |

All 8 mixed flips have a published margin below 0.07 (7 below 0.05): one driven by Karpo, five by
D3-Ultra, two by Utopia; the member-level flip lists are in `q46-shipping-smain.json`. The
largest single-member flip is Karpo on a ContractNLI question (published margin 0.404); it does
not move the mix. The Karpo flips include `GPQA-Diamond:test:50`, the P-set flip of section 3.
The Wilson lower bound of the mixed agreement is 98.98%, a hair under the 99.0% bound; the point
estimate (99.48%) passes and the bound is not adjusted.

Every bound is applied to the point estimate. The upper Wilson limit of the Karpo flip rate (1.52%)
is a hair over the 1.5% bound; the point estimate (0.91%) passes.

Supporting run on the per-question path (package Q45, shared-prefix reuse OFF, 133 rows, 651
units, `q45-resident-qualification.json`): packed Karpo mean abs dp 0.00514, flips 10/651 =
1.536%, which misses the 1.5% bar by one unit on that short prefix; the offline mix of that prefix
agrees on 99.69% (Wilson 98.89-99.92%), mean abs dp 0.00272, 2 low-margin flips. Q45 was stopped at
133 rows when the shipping configuration moved to prefix reuse, so this is evidence for the
per-question path only and is not the claim.

Gemma shared-prefix reuse (R4) is ON. It forwards the shared prefix once per multi-question row.
It is not bitwise to the per-question path (cause not identified, layout dependent); it is within
T3 against it on every multi-question row measured (`r4-prefix-reuse.json`,
`r4-default-addendum.json`): Utopia 85 rows, 0 of 1,312 question flips, max abs dp 0.0068;
Karpo 33 rows (23 S-main, 10 P-set), 0 of 327 flips, 327/327 mixed answers equal, max abs dp
0.0042, mean 1.07e-4. Single-question rows are unaffected (bitwise to the per-question path).
Speedup on rows with four or more questions: Utopia median 7.7x, Karpo median 4.4x.

Earlier measurement of Utopia and D3 alone at Q8_0 on the same 344 rows, per-question path
(`g2b-smain-ship-candidate.json`): D3 mean 0.00336, 9 flips; Utopia mean 0.00282, 6 flips. They
agree with the Q46 figures above.

Not measured, with reasons in section 6: S-main rows 345-860, the M and L strata, T3 of Q8_0
against the BF16 reference outside the sets above.

### Precision matrix (cell = source or status)

| Row | P-set 88 units | S-main 344 rows 1,538 units | S-main 345-860 | M 66 units | L 164 units |
| --- | --- | --- | --- | --- | --- |
| Utopia Q8_0 | BF16 only (section 3); Q8_0 12 rows bitwise to as-built (E5) | measured (Q46, section 4) | not run | not run | not run |
| D3 Q8_0 | BF16 only (section 3); Q8_0 12 rows bitwise to as-built (E5) | measured (Q46, section 4) | not run | not run | not run |
| Karpo packed W4A16 | BF16-decoded W4A16 (section 3); packed 12 rows max abs dp 0.0207 vs component reference (E5) | measured (Q46, section 4) | not run | not run | not run |
| Karpo W4A4 | not built | not built | not built | not built | not built |
| Shipped ensemble (resident) | 12 rows bitwise to each component run (E5) | measured (Q46, section 4) | not run | not run | not run |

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

Pass memory and bitwise equality, measured on the development branches before they were
integrated into the resident build (`e1-gemma-pass.json`, `e3-d3-workspace.json`,
`e2-nvfp4-gemm.json`; the integrated build is covered by the table below and by section 4):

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
reuse (R4) targets exactly these rows; the shipped build measures 12.17 s per request on all 344 rows (table below).

Resident ensemble in the shipping configuration (`e5-integration.json`, `q46-shipping-smain.json`,
`rc-gpu-check.json`):

| Quantity of the release | Value |
| --- | --- |
| Resident memory with three members loaded, after the first request (GPU-visible memory) | 78.66 GiB (81 GiB bound); weights 31.61 / 27.81 / 17.99 GiB for Utopia / D3-Ultra / Karpo (E5) |
| Peak memory during the longest admitted request | 87.96 GiB at the peak of a 32,768-token Gemma pass (E5 probe, reuse off); 82.79 GiB over the 344 S-main rows with reuse on (Q46); minimum host memory available 24.7 GiB (Q46) |
| Request latency, S-main 344 rows, reuse on, context 32,768 | mean 12.17 s, median 4.32 s, p90 26.80 s, max 111.3 s over 340 steady rows; 263 single-question rows mean 6.64 s, 77 multi-question rows mean 31.05 s (Q46) |
| Ensemble latency on S-main with R4 | 12.17 s per request, against 22.34 s per request for Utopia alone on the per-question path (G2b); 130 official Utopia-basis tokens per second, 1,380 summed over the members (Q46) |
| Latency, release module, 12 P-set rows, context 8,192 | single-question rows 3.3 to 4.8 s; multi-question rows 8.6 to 22.1 s; first request 71.4 s including load (`rc-gpu-check.json`) |
| Load time, three members (spawn to first answer or ready) | 64 to 100 s over four Q46 starts; `gufo serve decision` ready in 46.1 s and 63.1 s on two starts (page cache state not controlled; a cold-cache start was not measured) |
| Maximum admitted context | Utopia and Karpo: 32,768 tokens (a 32,768-token row ran with a 9.98 GB pass workspace); D3-Ultra refuses an input beyond its own limit and the row is answered with partial coverage (E5 probe); the D3 limit at 100,000 tokens was not tested |
| Admission refusal behaviour | each request is admitted against the free memory it needs plus a 2 GiB margin (E5 probe: 0.66 GB pass, 2.81 GB needed, 37.8 GB free); a request that does not fit is refused as a whole; the refusal itself was exercised only by CPU tests, not by exhausting the GPU |

## 6. Not verified

- S-main rows 345-860 (2,079 units) and the M (66 units) and L (164 units) strata were not run on the
  shipped build; the claim of record is the first 344 rows and the P-set.
- Karpo as W4A4 (the release arithmetic) is not built; Karpo ships as W4A16 and its flips against the
  published run are those of section 4. Karpo W4A4 numbers from the attribution study are follow-up work.
- The Gemma shared-prefix reuse is not bitwise to the per-question path; it is within T3 on the 118
  multi-question rows measured (85 Utopia, 33 Karpo), and D3 does not use it. The cause of the
  non-bitwise difference is not identified.
- T3 (Q8_0 against the BF16 reference) was not run on S-main; the evidence for Q8_0 is T2 against the
  published outputs and bitwise equality to the as-built path on 12 P-set rows.
- Utopia T1 against Torch (the Torch Utopia reference did not load within the host memory guard).
- FP8 for Utopia and D3: not measured, not shipped.
- Capacity invariance (the same input at two pass capacities) for the full resident engine beyond the
  bitwise checks of section 5.
- The P-set is 44 rows (40 published); its mixed resolution is 1/88. The 12-row GPU checks are smoke
  checks, not qualification.
- No human or task labels: all comparisons are against the published model outputs, not ground truth.
- D3 at 100,000 tokens: not run. A cold-cache start (page cache dropped) and the time to load from the
  network storage in the shipped build were not measured; the 405 s and 457 s of section 5 are from the
  loader packages.
- GPU memory exhaustion: the refusal path was not triggered by a real out-of-memory condition on the GPU.
- The serving path is exercised with one four-request smoke (one repeat) on the release module and 15
  fixtures earlier, not under load, and not with concurrent clients (`--max-connections 1`).
- The embedding tables of Utopia and Karpo were not compared byte for byte; no copy is shared.
- Traced requests were run in a separate process and not compared with the untraced pass.
- One Q46 chunk ended with SIGTERM after 62 rows (cause not investigated; the driver resumed and no row
  was lost or wrong). Peak and minimum-available memory readings are host-wide and shared with other
  processes on the compute host.
- The three D3 token misses of section 2 are an observation about the published run, not a proof.
- The Nix package (`flake.nix`) was not built as part of this release check.
