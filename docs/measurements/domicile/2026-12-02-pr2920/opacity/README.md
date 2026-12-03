# PR #2920: retained-buffer opacity regression qualification

Both no-attach geometry probes pass on source commit `1eb16ae432d137d30be50f35a68f852c6bde7097`.

- `geometry`: crop `(10,10,80,80)` submits opaque `1`; a commit that changes geometry to `(0,0,100,100)` without attaching a buffer submits opaque `0`.
- `geometry-inverse`: the same change in reverse submits opaque `0`, then opaque `1`.
- The production compositor source is unchanged. Only the provided test-client fixture patch is applied; the earlier proposed production fix is not applied.
- The client paints an 80-by-80 opaque green center at `(10,10)` and transparent borders in an ARGB buffer. Its declared opaque region names only the center.
- This exercises real Wayland client/server code and records production compositor-to-engine C ABI arguments. A small recorder replaces Chromium. It does not measure rendered pixels, hardware performance, or power.
- Each probe exits `0` inside the installed `runtime-test` on Strix, with software window storage and private HOME/runtime/cache. Only owned test processes are terminated.
- The isolated host has no logind, PAM service, or rtkit, and raising thread priority is denied. These diagnostics remain in private full logs; they are outside the opacity assertion.
- `qualification.json` records source/binary hashes and the engine pin mismatch. A matching optimized engine is still required before measuring PR #2920 hardware performance.

Reproduce in a separate checkout at that commit, with these helper files together:

```sh
git apply "$HARNESS/client-fixture.patch"
nix develop .#full --command cargo build -p domicile-compositor --bin domicile-compositor --bin test-client
nix develop .#full --command cc -Werror -pthread -shared -fPIC -Iplatform/core/engine/src/components/domicile/engine "$HARNESS/fake_engine.c" -o "$HARNESS/libdomicile_engine.so"
nix develop .#full --command ~/.local/bin/runtime-test -- env PROBE_PHASE=pr2920 python3 "$HARNESS/probe.py" geometry
nix develop .#full --command ~/.local/bin/runtime-test -- env PROBE_PHASE=pr2920 python3 "$HARNESS/probe.py" geometry-inverse
```

The driver defaults to `target/debug`. For an external Cargo target, set `DOMICILE_PROBE_BIN_DIR` to its absolute `debug` directory. CPU compilation and all runtime probes ran on compute; no live compositor was changed.
