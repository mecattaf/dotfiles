# Public steps (HANDOFF.md steps 3 to 5), 2026-12-10

All writes were made by the `gh` CLI after `gh api user --jq .login` printed `mecattaf`.

| Step | Result |
| --- | --- |
| Repository | https://github.com/mecattaf/reax-gufo-extension (public, owner `mecattaf`); `main` and tag `v0.1.0` at `ca57f0234a06433d8f9029a5e4dfdf949860f450` |
| Release | https://github.com/mecattaf/reax-gufo-extension/releases/tag/v0.1.0 (author `mecattaf`) |
| Digest of a clone of the public tag | `sha256:aee5e421eb95475229bfe9f0fcc5b75ce823bc289cfb6ea0109a1161c8eb5d91`, equal to the entry |
| Registry pull request | https://github.com/gufo-org/gufo-extension/pull/73 (author `mecattaf`, head `mecattaf:add-reax`, commit `f8611c1`, files `extensions/reax.json` and `index.json`) |

The registry required four more catalogue fields after HANDOFF.md was written (gufo-extension#71). The entry adds `base_model` "REAX-1.4", `quantization` ["Q8_0", "NVFP4"], `drafting` [] and `image_input` false (the provider refuses image parts). `registry.py index`, `check` (28 entries) and `verify reax` passed on upstream `8790aee`. The PR body gained the matching checklist item, and its Limits line now states the W4A4 attribution (`evidence/gpu/q1-karpo-a4-attribution.json`). The tagged repository was not changed.
