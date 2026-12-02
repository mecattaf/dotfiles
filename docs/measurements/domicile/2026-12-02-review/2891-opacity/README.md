# PR 2891: opacity follows a no-buffer geometry commit

Reviewed source: `cprussin/domicile` commit
`fb8bd35e841d9770fda57ed1aa94743e26db221d`.

The real compositor submits a retained buffer with stale opacity after a
`set_window_geometry` + `wl_surface.commit` that attaches no buffer.
The fixture uses the real Wayland client/server, software window storage and
a small C ABI recorder in place of Chromium. It proves the arguments/order
at the compositor-to-engine boundary. It does not render a Chromium frame,
measure GPU time, or qualify hardware power savings.

The client paints an 80-by-80 opaque green center at (10,10) and transparent
pixels elsewhere in an ARGB buffer. Its opaque region names only the center.

- `geometry`: initial geometry (10,10,80,80), then (0,0,100,100) without attach.
  The second submit must clear opacity so its transparent border can blend.
- `geometry-inverse`: initial geometry (0,0,100,100), then (10,10,80,80) without
  attach. The second submit must regain the opaque-window optimization.

## Observed results

On the original PR head both assertions fail:

```text
# geometry-red-trace.txt
SUBMIT surface=1 crop=10,10,80,80 opaque=1
SUBMIT surface=1 crop=0,0,100,100 opaque=1

# geometry-inverse-red-trace.txt
SUBMIT surface=1 crop=0,0,100,100 opaque=0
SUBMIT surface=1 crop=10,10,80,80 opaque=0
```

With `fix.patch`, both assertions pass: the second geometry submit has
`opaque=0`, and the inverse's has `opaque=1`. The full recorder traces are
beside this file. `fix.patch` moves the existing opacity calculation ahead
of both the retained-buffer remap and the new-buffer publish. It uses the
last buffer size for commits that attach none.

This proposal fixes the demonstrated remap path. An opaque-region-only
commit that causes no remap/submit is a separate engine redraw question;
seeing a `SET_OPAQUE` call alone does not prove that the already-visible
Chromium frame changes.

## Reproduction

Use a disposable host or runtime isolation. On Tom's fleet, every probe runs
through `~/.local/bin/runtime-test`; it must run on the target host too.
The driver gives only its test processes a temporary home/runtime/cache and
terminates those processes in `finally`. It never attaches to a live desk.
The script waits for the second ABI submit, not for a timing threshold.

Start with the exact source above and keep these helper files together in a
separate directory. Set `HARNESS` to that directory, then run in the checkout:

```sh
git apply "$HARNESS/client-fixture.patch"
nix develop .#full --command cargo build -p domicile-compositor --bin domicile-compositor --bin test-client
nix develop .#full --command cc -Werror -pthread -shared -fPIC -Iplatform/core/engine/src/components/domicile/engine "$HARNESS/fake_engine.c" -o "$HARNESS/libdomicile_engine.so"
nix develop .#full --command ~/.local/bin/runtime-test -- env PROBE_PHASE=red python3 "$HARNESS/probe.py" geometry
nix develop .#full --command ~/.local/bin/runtime-test -- env PROBE_PHASE=red python3 "$HARNESS/probe.py" geometry-inverse
```

Each original-head probe exits 1 at the opacity assertion. Apply the proposal
and rebuild before running the same probes with `PROBE_PHASE=green`:

```sh
git apply "$HARNESS/fix.patch"
nix develop .#full --command cargo build -p domicile-compositor --bin domicile-compositor --bin test-client
nix develop .#full --command ~/.local/bin/runtime-test -- env PROBE_PHASE=green python3 "$HARNESS/probe.py" geometry
nix develop .#full --command ~/.local/bin/runtime-test -- env PROBE_PHASE=green python3 "$HARNESS/probe.py" geometry-inverse
```

The driver defaults to `target/debug` in the current checkout. When using a
separate Cargo target, set `DOMICILE_PROBE_BIN_DIR` to its absolute `debug`
directory. Traces and the compositor/client logs are written beside the
helpers with mode/phase names. The isolated test has no logind, PAM service,
or rtkit; their startup diagnostics remain in those logs. No live service
is restarted or silenced. Full Chromium and full repository gates were not run.
