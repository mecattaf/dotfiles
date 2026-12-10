# V1: final correctness review of the release tree (single pass)

Reviewer: V1 (Opus), 2026-12-10, one pass and no panel, per Tom's standing rule.
Base: `prep/reax-native-gufo` at `a9730751` (E5's integrated head plus kit
commits). The reviewed tree is the export of that head
(`release/export_release.py`, 154 files), not the development tree. Fixes were
made on `reax/v1`, rebased onto prep after R4 (`804c5763`) and C5 (`caffc525`)
landed, and delivered to prep; R4's diff is reviewed in its own section.

Line numbers refer to the tree after the V1 commits.

## Fixed

| # | Where | Finding | Fix (commit) | Numerics |
| --- | --- | --- | --- | --- |
| F1 | `src/core.cpp` (old 217-245), `src/gemma/member.cpp` (old 120), `src/d3/member.cpp` (old 151) | The release tree still held the trace writer (`WriteTraceArray`/`WriteTraceIndex`, `std::ofstream` into a directory) and the part trace schema id `reax14-native-trace-part-v1`, although only the REAX_DEV diagnostics hook ever set `MemberPlan::trace`. A registry reviewer reads file writes outside model/cache paths as a hazard (scoping report 4.5 item 1), and `lint_release.py` failed with PROFILEID on both member files. | `MemberPlan::trace` is now a `std::shared_ptr<TraceSink>` (interface in `src/core.hpp`); the directory sink, both writers and the schema id live in `src/dev/trace_env.*`, which the export omits. Index files keep their fields and order (the sink puts the schema first; `dev_test` checks it). (`39be551e`) | none: untraced forwards make the same calls |
| F2 | `src/extension.cpp:11`, `src/provider.cpp:20`, `src/common/safetensors_files.hpp:4` | Comments named the development repository and an account (lint HOSTNAME). | Reworded. (`cfb3660a`) | comment only |
| F3 | `src/gemma/donor/` | 13 vendored donor headers that no built source or test includes (1,732 lines): the donor's generative `engine.hpp`, `cycle_trace.hpp` (an `ofstream` draft tracer), the draft/speculation and chat-runner headers. Dead code a reviewer must still read. | Removed; `VENDORED.md` lists what is not copied. (`42158979`) | not compiled before or after |
| F4 | 52 files (donor, `src/d3/engine.hip`, `src/d3/half.*`, `src/gemma/donor/hip/nvfp4_gemm.*`, `src/pass_allocator.hpp`, `src/common/q8_quantize.hpp`) | No `SPDX-License-Identifier` line. | `// SPDX-License-Identifier: MIT` as line 1 (every one is MIT by provenance: franzmoca/gemma4-gufo-extension and Gufo kernels, pplx_decider, REAX core); `VENDORED.md` records that REAX added them. Files that name Apache-2.0 keep it. (`f39e5c8a`) | comment only |

Integrated in the same delivery (orchestrator item 1, not a finding): E5's
side commit `8508a85b` (fused NVFP4 GeGLU for Karpo's gate|up), cherry-picked
as `75a79315`. Reviewed: the fused route is taken only when the chunk has
at least 96 rows (`Nvfp4F16GeGluGemm` returns false otherwise and the
`Project` + `GeGluPacked` route runs, `executor.cpp:1344`), writes binary16
GeGLU rows into `gate_` (which holds `mlp_rows x 2 x ffn` FP32, more than the
`rows x ffn` binary16 it writes), uses each segment's own row scale
(`nv_row_scale`, per row) and needs `half_only(ffn_down)`, which holds for
NVFP4. Decision MLP chunks are whole up to 4,096 rows and at least 1,921 rows
past that, so only virtual branches of 17-95 rows keep the unfused route.

## Open (not fixed here, or fixed by another package)

| # | Where | Finding | Why not fixed / risk |
| --- | --- | --- | --- |
| O1 | `tests/cpu_profile_construction.py`, `tests/differential_sidecar.py` | Export lint: HOSTPATH (9), HOSTNAME (3), PROFILEID (8) in dev-only Python checks. | Resolved by C5 (`651ede78` moved them to `tools/dev-tests/`, which the export omits). The export of the freeze candidate lints clean. |
| O2 | `src/d3/member.cpp:109` | Under the runner the D3 engine keeps its activation pointers into the arena after `Run` returns (the Gemma member drops its workspace with an RAII guard, `gemma/member.cpp:72`). | Safe as written: every `Run` reserves before `Scores`, `Impl::Reserve` unreserves before its `Take` (`d3/engine.hip:975`), and `Forward` refuses when nothing is reserved. Only `Residency()` (dev diagnostics) reports the stale capacity. Low. |
| O3 | `src/gemma/member.cpp:54`, `src/d3/member.cpp:79` | Load admission uses a pre-load figure (Gemma `Engine::WeightBytes`, a formula that mirrors the uploader; D3 the sum of source tensor sizes). Equality with the uploaded bytes is not asserted. | D3's figure includes the host-side readout and output norm (about 5.2 MB more than uploaded: conservative). A Gemma miss is bounded by the 2 GiB margin and shows as an upload allocation failure, not a crash. Low. |
| O4 | `src/gemma/donor/hip/device_model.cpp:286` | A fused NVFP4 group (q|k|v, gate|up) keeps only its first segment's `input_global_scale`. | Unused: W4A16 ships (`static_assert`, `provider.cpp:49`) and no A4 code exists. Must become per segment if W4A4 is ever enabled. Informational. |
| O5 | `src/gemma/donor/hip/executor.cpp:886` | A Gemma virtual branch of 16 rows or fewer throws `runtime_error` at Run time, failing the whole request, instead of being refused at planning. | Unreachable in practice: the karpo-blocks template adds its fixed prompt and option block to every branch (the smallest P-set request plans 246 Gemma tokens). It fails closed (no partial answer). Informational. |
| O6 | `src/gemma/donor/hip/attention_wmma.hip.cpp:554` | Compiler warning: `v_following` may be used uninitialized. | Pre-existing donor code: on the last unrolled step `v_cur = v_following` copies an unset value that is never read. Harmless. |
| O7 | `extension.cmake` | `-ffast-math -fno-finite-math-only` on the Gemma GEMM sources; `-fno-fast-math -ffp-contract=off` on attention, GEMV, MoE and D3. | Qualified as built; a reviewer will read the flags (scoping 4.4/item 16). README text, not code. |
| O8 | release route | Weight shards are not re-hashed at load; identity is the four pinned small files (`release_layout.hpp:30`) plus each readout's SHA-256. | Design: `gufo model install` verifies every file against `models.lock.json`. Loaders still bound-check every header (below). |

## R4 shared-prefix reuse (brief review)

R4 landed as `644fbed3`, `c70f4919`, `524c6699` and `804c5763` with
`kGemmaPrefixReuse = false`. `e4120076` then shipped it on
(`src/release_defaults.hpp:20`), within T3 on 85 Utopia and 33 Karpo
multi-question rows, with M9 (bitwise or at most 1e-6) not met.

- On, the shipped path. Each layer runs the shared rows and then each
  branch. Each branch writes its K/V at positions [S, S+b) of the single K
  and V slabs and attends before the next branch overwrites them, all on one
  stream, so the order is correct. Global key ends are S for the shared rows
  and S+b for a branch's rows, and `key_limit` is the segment end. Sliding
  layers keep their causal window by position, and the ring (window + rows)
  never wraps inside one pass. `GemmaMember::Plan` reserves and admits
  S + sum(b) rows through `Engine::PassRows` (`gemma/member.cpp:45-49`).
  `Engine::Forward` takes the shared pass only when that fits the
  workspace and every virtual branch has at least 96 rows. Otherwise, and
  for traced forwards, it runs the per-question passes. The markers are
  layout rows, so each is read out exactly as before.
- Off was inert by reading. With one decision segment, `ForwardImpl`
  computes the same key ends, `key_limit` and row offsets as before. R4
  measured Utopia 10/10 and Karpo 8/8 rows bitwise against ext-r1.
- Fused GeGLU with reuse. R4's Karpo reuse evidence predates the fused
  GeGLU. The shared pass runs MLP chunks of at least 96 rows, so the fused
  route is taken there and in every per-question pass the reuse rule
  admits. The V1 GPU job (below) checks the combination against R4's
  reuse-on Karpo rows.

| # | Where | Finding | Status |
| --- | --- | --- | --- |
| R1 | `src/gemma/engine.hpp:80` | The comment said the reuse probabilities "are meant to be bitwise". R4 measured 37/85 Utopia and 6/20 Karpo rows bitwise, all within T3. | Fixed: the comment states the measured result (V1 commit "reuse is the build constant only"). |
| R2 | `src/gemma/engine.{hpp,cpp}` | `Engine::SetPrefixReuse` and `prefix_reuse()` had no caller, so the runtime flag always equalled the constant. | Fixed: removed. `Forward` reads `kGemmaPrefixReuse`, and every request takes the same branch as before. |
| R3 | `tests/profile_test.cpp:157` | After `e4120076`, `reax.profile` aborted in both builds ("release metadata assertion failed"): the test still required the default to be off. | Fixed: it asserts the shipped default. The test is C5's path; V1 fixed it because C5 had finished and the freeze needs green tests. |
| R4 | `src/gemma/donor/hip/executor.cpp` | The cause of the non-bitwise reuse results is open (R4's blocker). It is deterministic, it depends on the layout and not the member, and it is not in the member GEMMs. | Open, not a correctness defect: within T3, and the decision was made with numbers. |

## Reviewed, no finding

In the order the package asked for:

- Admission and refusal (`src/core.cpp`). Planning catches only
  `std::invalid_argument` (unsupported member, partial coverage, line 290).
  Admission needs `TakeBytes(max PassBytes) + 2 GiB` against
  `min(device free, host MemAvailable)` (`pass_arena.cpp` `QueryLiveMemory`)
  and throws before any member runs (line 314). `PassBytes` failures, the
  arena map (`Begin`), every `Run` and every `Reset` throw out of `Decide`:
  the whole request fails and nothing retries with fewer members (line 346).
  Load admission checks each member's weights plus the margin, largest first.
- Pass arena (`src/pass_arena.*`). Map per request, rewind after each member
  with a device synchronize, unmap at the end, also on exceptions (`End` syncs
  before `ReleaseTransient`). `Take` cannot underflow (`offset <= size`).
  Gemma takes exactly `PassBytes` (two whole 2 MiB takes, `CountedPass` check
  at `gemma/engine.cpp:163`); D3 one take of `PassBytes`, admitted as
  `TakeBytes` (`d3/member.cpp:92`). ScratchArena carves at 2 MiB.
- KV aliasing (`decision_pass.hpp:118`, `executor.cpp` `CreateDecisionCache`).
  One K slab and one V slab for all layers: a layer writes positions [0, n)
  and reads only keys below `n` (global) or in its window (sliding, ring =
  window + rows, so no wrap) on the same stream before the next layer
  overwrites. Each request writes before it reads; freshly mapped pages are
  never read first. The decision executor's stream is destroyed on release;
  the arena synchronizes before unmapping.
- Row chunks. `DecisionMlpChunk` (`decision_pass.hpp:54`) never exceeds the
  4,096-row buffers, starts on 128-row tiles, and leaves the last chunk at
  least 1,921 rows (checked for n up to 32,768). D3 FFN chunks of 24,576 rows
  (a multiple of the 256-row tile) only past the ordinary pack cap.
- Loaders. `common/safetensors_files.cpp`: Gufo's checked header parse, then
  per tensor begin <= end, end inside the file after the header (no
  overflow), byte length = elements x dtype bits with 64-bit overflow checks,
  shard names without paths, a tensor name in one shard only, and an index
  whose weight_map matches the shards exactly. Gemma and D3 bind every text
  tensor by exact dtype and shape (`Require`), refuse unknown or doubly-bound
  tensors, check alignment, and pin the readout by SHA-256. JSON metadata is
  size-bounded (1-128 MiB). `tokenizer.json`: ids are integers below the
  vocabulary size, no id twice (so every id present), added tokens must equal
  their vocabulary entry, special tokens resolved through added tokens only;
  special-token text in user content is escaped before tokenizing
  (`gemma/protocol.cpp:110`), and markers are positional, not parsed.
- NVFP4 scales. Weight global scales are positive and finite at bind and at
  upload; each row carries `1 / weight_global_scale` of its own segment
  (`device_model.cpp:263`), so fused groups keep per-segment scales; NaN
  E4M3FN block scales are counted on the device after upload and refused
  (`device_model.cpp:592`); widths must be multiples of 32.
- Thread use at load. Quantize-at-load and D3 materialization use
  `std::jthread` (joined at scope exit) or `VisitMappedChunks`; the workers
  only quantize and copy (nothing throws inside a thread); blocks or units
  straddling a chunk run afterwards from the mapping. 16 threads, members
  loaded one after another.
- Release/dev split. No `getenv`, `NIX_BUILD_CORES`, process, network,
  `dlopen` or static-initializer side effects in the exported `src/`; the
  `#if defined(REAX_DEV)` includes name files the export omits. No source in
  `extension.cmake` is missing from the export, and every exported `.cpp`/
  `.hip` is built.

## Not reviewed

Kernel arithmetic beyond call-site contracts (attention_wmma, half_gemm,
nvfp4_gemm, moe*, the ggml kernels, D3 `engine.hip` numerics); the donor BPE
tokenizer and the two chat/decision templates (qualified by the 2,878-row
token parity); `release/` tooling and docs; `tests/` (C5); the dev routes in
`src/dev/` beyond the trace move.

## Verification

CPU (compute, `wp/V1/cpu_tests.sh` on the source of `f39e5c8a`, fused GeGLU
and every fix included): module builds REAX_DEV=ON and OFF, `core_test`,
`profile_test`, `dev_test` (including the moved trace writer and the index
schema order), ctest ON/OFF, `gemma_contract_test`, `gemma_pass_test`,
`d3_pass_test`, the 160-case differential core check (max |error| 8.9e-16)
and `gufo extension diagnose` on both modules: ALL PASS. The OFF module holds
none of the trace or environment strings (`REAX_TRACE_DIR`,
`reax14-native-trace`, `trace-part`, `NIX_BUILD_CORES`): 0 matches; the ON
module holds them (6).

Export lint: the export of `f39e5c8a` lints with HOSTNAME 3, HOSTPATH 9 and
PROFILEID 8, all in `tests/` (O1); `src/` is clean. The export of a trial
merge of `f39e5c8a` with C5's `7543e94a` (dev-only checks moved out of
`tests/`) lints clean: summary `{}`, exit 0, 138 files.

GPU: GPU_RESULT_PENDING
