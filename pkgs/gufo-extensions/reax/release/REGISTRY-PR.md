<!-- Registry pull request for gufo-org/gufo-extension, modelled on the merged entries for
     unlimited_svg (#66), granite (#48) and hymemory (#45).
     Placeholders filled by release/HANDOFF.md step 9: @@COMMIT@@, @@DIGEST@@, @@TAG@@, @@RC_COMMIT@@
     and the measured values listed under "Quality numbers" at the end of this file. -->

TITLE: Add reax 0.1.0 (REAX-1.4 decision ensemble, three members resident, official weights, gfx1151)

BODY:

Adds a native REAX-1.4 decision provider: one request with several questions in, one calibrated probability
distribution per question out, on the Strix Halo GPU. It reads the official `decisionmodels/REAX-1.4` release
files, runs its three members (Utopia, Karpo, D3-Ultra) resident in one Gufo process, and mixes their outputs
with the release's own weighting. It is an independent port and is not affiliated with the REAX authors.

## Release

- Extension and version: `reax` 0.1.0
- Commit: [`@@COMMIT@@`](https://github.com/mecattaf/reax-gufo-extension/tree/@@COMMIT@@)
- Source digest: `@@DIGEST@@`
- Changes since the previous release: new extension ([release @@TAG@@](https://github.com/mecattaf/reax-gufo-extension/releases/tag/@@TAG@@))

## Checklist

- [x] Source license (SPDX): `MIT AND Apache-2.0`.
  - The extension's own code is MIT. Files ported from Apache-2.0 sources keep their SPDX line.
  - Donors, their licence texts and the files each one contributed are in `LICENSES/` and
    [THIRD_PARTY_NOTICES.md](https://github.com/mecattaf/reax-gufo-extension/blob/@@COMMIT@@/THIRD_PARTY_NOTICES.md).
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
  - `ctest -L reax -LE gpu` and the GPU label passed; one decide request was served from the installed module.
  - [install-verification-0.1.0.json](https://github.com/mecattaf/reax-gufo-extension/blob/@@COMMIT@@/docs/artifacts/install-verification-0.1.0.json)
    records the steps for the preceding commit `@@RC_COMMIT@@`, because a file cannot name the commit that
    contains it. The release notes record the run on the tag, which differs from it only in documentation.
- [x] Evidence: [docs/QUALITY.md](https://github.com/mecattaf/reax-gufo-extension/blob/@@COMMIT@@/docs/QUALITY.md)
      with [docs/artifacts/](https://github.com/mecattaf/reax-gufo-extension/tree/@@COMMIT@@/docs/artifacts).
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
- Per member on S-main (first 344 rows, 1,538 units), Q8_0, against the published per-part probabilities:
  D3 mean abs dp 0.00336 and 9 flips (0.59%), Utopia 0.00282 and 6 flips (0.39%); every flip is at a published
  margin below 0.08.
- Mixed agreement, Karpo and speed: @@QUALITY_SUMMARY@@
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

- gfx1151 only; all three members are resident, which uses most of the 128 GB of unified memory (@@MEMORY_SUMMARY@@).
- Karpo runs W4A16 (packed NVFP4 weights, 16-bit activations), not the release's W4A4; the one P-set flip that follows
  from this is documented in `docs/QUALITY.md`.
- Utopia T1 against Torch was not measured; see `docs/QUALITY.md` section 6 for the full list.

## Not run on the tagged commit

- @@NOT_RUN@@

🤖 Generated with [Claude Code](https://claude.com/claude-code)

## Quality numbers to substitute (from docs/QUALITY.md after Q45/Q7)

- `@@QUALITY_SUMMARY@@`: one sentence with S-main mixed agreement (with Wilson interval), Karpo flips, ensemble latency.
- `@@MEMORY_SUMMARY@@`: idle and peak resident memory.
- `@@NOT_RUN@@`: what section 6 of QUALITY.md lists as unverified, as bullets; "nothing beyond section 6" only if true.
- `@@RC_COMMIT@@`: the commit the receipt was taken on (HANDOFF step 7).
