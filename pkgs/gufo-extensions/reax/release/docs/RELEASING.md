# Releasing

1. Export the tree: `python3 release/export_release.py <commit> <out>` (in the
   development repository), then `python3 release/lint_release.py <out>`. Lint must pass.
2. Commit the export to the standalone repository and build it with `gufo extension install`.
3. Run the CPU tests and the GPU smoke test; record the receipts in `docs/artifacts/`.
4. Fill `docs/QUALITY.md` from the receipts.
5. Tag `vX.Y.Z`. A release is never edited after tagging; a fix is a new version.
6. Compute the digest with the registry's `tools/registry.py digest` on a clean clone of
   the tag, then add the registry entry from `release/registry/reax.json`.
7. Run `registry.py index`, `check` and `verify reax`.
