# registry/reax.json

The `extensions/reax.json` entry for gufo-org/gufo-extension, final for the 0.1.0 release candidate:

- `revision`: the tagged commit `v0.1.0` of the prepared repository (`ca57f0234a06433d8f9029a5e4dfdf949860f450`).
- `digest`: `registry.py digest` of a clean clone of that commit.

`registry/pr-body.md` is the pull request description, with the same commit and digest filled in. If the repository is
ever re-created with a different commit (a rebuilt export, a changed document), regenerate both values with
`registry.py digest` and replace them here and in `pr-body.md`; `release/HANDOFF.md` step 4 compares them.
`verify_release.sh` fills its own commit and digest into a private copy of the registry, runs `index`, `check` and
`verify`, and leaves the registry clone it was given untouched.
