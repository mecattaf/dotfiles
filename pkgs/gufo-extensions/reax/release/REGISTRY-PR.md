<!-- Registry pull request for gufo-org/gufo-extension. The filled body is registry/pr-body.md (commit, digest and tag
     are final: release/HANDOFF.md step 5 uses that file unchanged). Title:
     Add reax 0.1.0 (REAX-1.4 decision ensemble, three members resident, official weights, gfx1151) -->

TITLE: Add reax 0.1.0 (REAX-1.4 decision ensemble, three members resident, official weights, gfx1151)

BODY:

Adds a native REAX-1.4 decision provider: one request with several questions in, one calibrated probability
distribution per question out, on the Strix Halo GPU. It reads the official `decisionmodels/REAX-1.4` release
files, runs its three members (Utopia, Karpo, D3-Ultra) resident in one Gufo process, and mixes their outputs
with the release's own weighting. It is an independent port and is not affiliated with the REAX authors.

## Release

- Extension and version: `reax` 0.1.0
- Commit: [`ca57f0234a06433d8f9029a5e4dfdf949860f450`](https://github.com/mecattaf/reax-gufo-extension/tree/ca57f0234a06433d8f9029a5e4dfdf949860f450)
- Source digest: `sha256:aee5e421eb95475229bfe9f0fcc5b75ce823bc289cfb6ea0109a1161c8eb5d91`
- Changes since the previous release: new extension ([release v0.1.0](https://github.com/mecattaf/reax-gufo-extension/releases/tag/v0.1.0))

## Checklist

- [x] Source license (SPDX): `MIT AND Apache-2.0`.
  - The extension's own code is MIT. Files ported from Apache-2.0 sources keep their SPDX line.
  - Donors, their licence texts and the files each one contributed are in `LICENSES/` and
    [THIRD_PARTY_NOTICES.md](https://github.com/mecattaf/reax-gufo-extension/blob/ca57f0234a06433d8f9029a5e4dfdf949860f450/THIRD_PARTY_NOTICES.md).
  - The Gemma donor and the D3 engine derive from registry-listed or public MIT extensions; the record
    is `src/gemma/donor/VENDORED.md`.
- [x] Model weight licenses and how users obtain the weights: Apache-2.0 for the release and each member,
      checked against the pinned upstream files. Not bundled and not re-hosted.
  - `gufo model install reax-1.4` downloads `decisionmodels/REAX-1.4` at revision
    `5fe7ccea482bc7d63c65296eae1df5763ce04564`.
  - `models.lock.json` pins every file by size and SHA-256.
- [x] The maintainer listed in the entry, `@mecattaf`, agrees to be contacted about it.
- [x] Builds with `gufo extension install <source>@<commit>` on: Linux x86-64, gfx1151, Gufo 0.41.0
      (`06aea4c2a05a199eb053e10a14ec6ee4b858673f`, API 0.3.76).
  - This exact commit installed by URL into an empty store and again from a fresh clone with the network
    off (`unshare -rn`); Gufo recorded the digest that `registry.py digest` gives on a clean clone.
  - The model installed offline from a pre-seeded cache, every file verified against the lock and linked
    rather than copied.
  - `ctest -L reax -LE gpu` (12 tests) and the GPU smoke test passed; `gufo serve decision` answered four requests from the
    installed module, bitwise equal to `gufo decide`; the release module answers 12 P-set and 8 S-main rows bitwise equal to
    the module that the S-main measurement used.
  - [install-verification-0.1.0.json](https://github.com/mecattaf/reax-gufo-extension/blob/ca57f0234a06433d8f9029a5e4dfdf949860f450/docs/artifacts/install-verification-0.1.0.json)
    records the steps for the preceding commit `f9626b9f56b2897d10ec3f408e68278bc13f0bcf`, because a file cannot name the commit that
    contains it. The tagged commit differs from it only in documentation and this receipt.
- [x] Evidence: [docs/QUALITY.md](https://github.com/mecattaf/reax-gufo-extension/blob/ca57f0234a06433d8f9029a5e4dfdf949860f450/docs/QUALITY.md)
      with [docs/artifacts/](https://github.com/mecattaf/reax-gufo-extension/tree/ca57f0234a06433d8f9029a5e4dfdf949860f450/docs/artifacts).
      Comparisons are against the published official outputs and against the official Torch code on the same GPU:
  - token parity and an official-mix replay over all 140,620 published rows;
  - per-member and mixed agreement on the P-set and on S-main;
  - loader tensor identity against the qualified GGUFs;
  - speed and memory, with what was not verified listed in section 6.
- [x] `index.json` regenerated with `tools/registry.py index`; `tools/registry.py check` and
      `tools/registry.py verify reax` pass.

## What it is and what was measured

REAX-1.4 is an ensemble of three language-model members that each score a decision request; the release mixes
their probabilities, renormalizing over the members that support the request. The headline measurement is
fidelity to the official outputs.

- Token counts equal the official counts on 2,878 of 2,878 rows for both Gemma members and on 2,875 of 2,878
  for D3 (three rows one token apart).
- The native mixer reproduces the official mix on all 140,620 published rows with 0 mismatches, 403 partial-coverage
  rows included (max error 1.1e-16).
- The shipped configuration (three members resident in one process, Utopia and D3 at Q8_0, Karpo packed NVFP4 with
  16-bit activations, Gemma shared-prefix reuse on) was run on S-main, the first 344 rows (1,538 question units), and
  compared with the published per-part probabilities: Utopia mean abs dp 0.00282 and 6 flips (0.39%), D3-Ultra 0.00336
  and 9 flips (0.59%), Karpo 0.00440 and 14 flips (0.91%); every bound of the plan is met.
- Mixed agreement, Karpo and speed: mixed agreement on those 1,538 units is 99.48% (Wilson 95%: 98.98-99.74%; bound 99.0%), mixed mean abs dp 0.00249; all 8 mixed flips are at published margins below 0.07. The ensemble answers a request in 12.2 s on average (median 4.3 s) with prefix reuse on.
- Utopia and D3 are quantized to Q8_0 at load from the official files; Karpo's NVFP4 is used verbatim.

## For the review checklist

- **`extension.cmake`.** It declares targets, per-file HIP compile options (justified in the README) and a
  configure check for `hip::host` and `roc::hipblas`. It runs no process, downloads nothing and includes no other file.
- **Headers and version range.** Runtime code is C++ and HIP over `<gufo/ext/...>` headers. The experimental and
  family headers it includes are listed in `docs/HEADERS.md` with the reason. `api_version` is a floor only,
  because v0.41.0 rejects a bounded range at configure (#56).
- **Shipped code.** No network access, child process, environment read or file write. Model files are read only
  from the model directory Gufo passes. The release build contains none of the development paths, tracing or profiles.
- **Size.** About 24k lines including a vendored Gemma donor (`src/gemma/donor/VENDORED.md`). The tree is large; the
  donor files are unchanged apart from the hunks listed there.
- **Weights.** Official files at a pinned revision; nothing is converted or re-hosted.

## Limits

- gfx1151 only; all three members are resident, which uses most of the 128 GB of unified memory (78.7 GiB of GPU-visible memory after load, 88.0 GiB at the peak of a 32,768-token Gemma pass).
- Karpo runs W4A16 (packed NVFP4 weights, 16-bit activations), not the release's W4A4; the one P-set flip that follows
  from this is documented in `docs/QUALITY.md`.
- Gemma shared-prefix reuse is on and is not bitwise to the per-question path; it is within the plan's T3 bound on the
  multi-question rows measured (0 flips in 1,639 question units).
- Utopia T1 against Torch was not measured; see `docs/QUALITY.md` section 6 for the full list.

## Not run on the tagged commit

- S-main rows 345-860 and the M and L strata were not run on the shipped build (`docs/QUALITY.md` section 6).
- Karpo as W4A4 is not built, and T3 against a BF16 reference was not run on S-main.
- D3 at 100,000 tokens, a cold-cache start and a real GPU out-of-memory refusal were not tested.
- The GPU checks ran on the release module built from `f9626b9f56b2897d10ec3f408e68278bc13f0bcf`; the tagged commit differs from it only in
  documentation and the receipt file.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
