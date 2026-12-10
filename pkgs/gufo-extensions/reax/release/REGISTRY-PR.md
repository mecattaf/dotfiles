<!-- Draft of the registry pull request body, following the registry's pull request template.
     Placeholders (OWNER, COMMIT, DIGEST, GUFO-REV) are filled by the finalizing step. -->

## Release

- Extension and version: reax 0.1.0
- Commit: COMMIT
- Changes since the previous release: new extension

## Checklist

- [ ] Source license (SPDX): MIT AND Apache-2.0. The extension's own source is MIT; files ported from
      Apache-2.0 sources keep their SPDX line; donors and licence texts are in `LICENSES/` and
      `THIRD_PARTY_NOTICES.md`.
- [ ] Model weight licenses and how users obtain the weights: Apache-2.0 (the release and each of its three
      members, checked against the pinned upstream files). Not bundled and not re-hosted:
      `gufo model install reax-1.4` downloads `decisionmodels/REAX-1.4` at revision
      `5fe7ccea482bc7d63c65296eae1df5763ce04564`, pinned per file by size and SHA-256 in `models.lock.json`.
- [ ] The maintainers listed in the entry agree to be contacted about it
- [ ] Builds with `gufo extension install <source>@<commit>` on: Linux x86-64, gfx1151, Gufo 0.41.0 (GUFO-REV)
- [ ] Evidence: `docs/QUALITY.md` and `docs/artifacts/` in the source repository (install by URL and offline,
      CPU and GPU test results, agreement with the reference, speed and memory)
- [ ] `index.json` regenerated with `tools/registry.py index`; `tools/registry.py check` passes

## For the review checklist

- No network, process launching or environment reads in the extension's source (`docs/HEADERS.md` lists the
  experimental and family headers used). The release build contains none of the development paths.
- `extension.cmake` only declares targets, per-file HIP compile options (justified in the README) and a
  configure check for `hip::host` and `roc::hipblas`.
- About 24k lines of source including a vendored Gemma donor (record: `src/gemma/donor/VENDORED.md`).

## Limits

- gfx1151 only; all three members resident (about 80.5 GiB idle, 92.4 GiB peak).
- Quality and speed figures are in `docs/QUALITY.md`, with what was not verified.

## Not run

- (filled from `docs/QUALITY.md` section 5)
