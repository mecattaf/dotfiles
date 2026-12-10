# registry/reax.json

The `extensions/reax.json` entry for gufo-org/gufo-extension. Two values are placeholders until the
release is cut, and `release/HANDOFF.md` fills both mechanically:

- `revision`: 40 zeros, replaced with the tagged commit (`git rev-parse v0.1.0^{commit}`).
- `digest`: `sha256:` plus 64 zeros, replaced with `registry.py digest` of a clean clone of that commit.

Owner, maintainer and URLs are final. `verify_release.sh` fills both values into a private copy of the
registry, runs `index`, `check` and `verify`, and leaves the registry clone it was given untouched.
