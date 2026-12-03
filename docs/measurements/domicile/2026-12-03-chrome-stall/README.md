# Native Chrome stall investigation — December 3, 2026

The spontaneous Zenbook freeze was **not reproduced** in two completed, isolated AMD runs of the exact installed Domicile/engine pair. This does not clear the Intel/DRM desktop. The separate, deliberately induced GPU pause below validates that this harness can distinguish continuing JavaScript work from frozen browser pixels. It is not a reproduction of the reported bug or evidence that its cause is a GPU-process hang.

The blocking field report and its 67–69-second Chrome animation-observer warnings are in [Domicile #2458](https://github.com/cprussin/domicile/issues/2458#issuecomment-7376504232). [Yesterday's isolated popup reproduction](https://github.com/cprussin/domicile/issues/2458#issuecomment-7355874480) remains a separate proven visual bug. Upstream merged [#2925](https://github.com/cprussin/domicile/pull/2925) for its resize/redraw ordering overnight; that fix was **not applied to these runs**, and its effect on the broader freeze has not been established.

## Exact environment

- Domicile source `a7bd6e7092fd1a7ad32a59d31f80a4881042e234`, checked engine `1ceb647b0beda0ed2c956786c12e3b8772438b99`, engine series `sd9eba9eb0cf3`. `domicile --version` identifies the engine's Chromium source as `0bbb12f005c462ba2dc56f82940d9d1820dccce6`, built December 2 at 14:48:49 UTC.
- Native Google Chrome `157.0.8103.78`, Wayland. Embedded Chromium `160.0.8179.0`.
- AMD Ryzen AI Max 300 host, Radeon 8060S / STRIX_HALO, amdgpu, Linux 7.3.4, Mesa 26.1.5. Both browsers report hardware ANGLE/radeonsi renderers; Weston also uses GL. See each run's GPU JSON and Weston log.
- Weston 16 headless GL → nested Domicile → native Chrome. Stock Manganese, dark, reduced motion, window effects off. Generated bookmarks and a local HTTP fixture only; no accounts, extensions, personal history or profile copies.
- Each run uses `runtime-test` on the compute host, with private `/run/user`, PID/IPC namespaces, HOME/XDG directories and a private D-Bus. The installed wrapper's `--allow-gpu` exposes the render node and KFD; no physical DRM card nodes are exposed. These runs do not exercise physical scanout, Intel fences, mixed-refresh displays or real input hardware.

The package path in the harness was independently evaluated from the pinned fleet input and matches the Zenbook deployment package. The exact source and engine were also checked using `domicile --version`; no Nix build or deployment was needed.

## Completed runs

| Run | Workload | Observed result |
|---|---|---|
| [Two windows](amd-hidpi-multi/analysis.json) | 60 query-edit cycles, native tab switching, window focus changes, 12 Overview show/hide pairs, then 85 s passive observation. 139 s total; 688 recorded actions. Actual nested output: **5760×3600 physical, 2880×1800 logical, scale 2**, confirmed by Wayland output events and PNG dimensions. | No spontaneous freeze or long-animation warning. 2,617 matched frame callbacks; maximum 1.008 s. Obscured windows are intentionally throttled; 140 compositor frame-deadline fallbacks were recorded, with no expired-buffer messages. |
| [Static page / first repaint](amd-static2/analysis.json) | 90 cycles, two Chrome tabs in one native window, 18 Overview show/hide pairs; then 85 s without DOM repainting or a running RAF loop. A server-side state change requests a repaint before screenshot capture. 161 s total; 1,007 recorded actions. **2880×1800 physical, 1440×900 logical, scale 2**. | No spontaneous freeze. 888 matched frame callbacks; maximum 45.684 ms; no callback over 250 ms, no frame-deadline fallback and no unmatched callback at the end. [Pre-capture receipts](amd-static2/post-idle-pre-capture.json) show server version 1 and its RAF callback acknowledged, plus a new native surface commit, before either screenshot. |
| [Deliberately induced diagnostic control](amd-induced-control4/fault-control.json) | Same pair and 2880×1800 output. CDP identifies the owned native Chrome GPU process; its command line and private-profile path are checked in the private PID namespace. It receives SIGSTOP for 6.329 s and SIGCONT in a `finally` block. | JavaScript tick count advances **169→200**, while RAF remains **812** and the browser-content pixel region is identical in screenshots 3.165 s apart. After resume, ticks reach 232, RAF reaches 989 and those pixels change. **No frame callback exceeds 52 ms**, even though the browser visibly stops drawing. |

The control's [pixel comparison](amd-induced-control4/pixel-control.json), [first state](amd-induced-control4/fault-0-state.json), [second state](amd-induced-control4/fault-1-state.json) and [resumed state](amd-induced-control4/fault-resumed-state.json) are included. Its image region `(40,350)–(2840,1750)` excludes the desktop clock. JavaScript/DOM samples and screenshots are sequential, not atomic; the frozen interval is independently corroborated by the protocol and compositor logs.

The important diagnostic distinction is that **a client can stop submitting frames while its page timers keep working, leaving no late Wayland frame callback to diagnose**. Callback latency alone is therefore insufficient to rule out the field symptom. The controlled pause demonstrates this measurement distinction; it does not identify which layer fails on the Zenbook.

## Repeating the workloads

Copy `harness/` to `/tmp/chrome-stall-20261203/harness` (the fixture config uses this asset path). Requirements: Linux, Python 3, fonts/fontconfig, D-Bus, Weston 16 with headless GL, vulkaninfo, hardware render-node access and a matching Domicile/Chrome installation.

The defaults name the immutable Nix tools used here. On another installation set `DOMICILE_BIN`, `WESTON_BIN`, `VULKANINFO_BIN`, `NATIVE_CHROME_BIN` and `DBUS_RUN_SESSION_BIN` to your own executables. Keep the matching source/engine pair. The wrapper must support the requested device option; the render-only form is useful on Intel without KFD. A render-only-capable declared wrapper is included as `harness/runtime-test` (from the December 2 dotfiles update); the AMD runs used the installed wrapper with `--allow-gpu`. Install the declared wrapper first if the required option is unavailable. Do not run these commands against a live desktop runtime.

```sh
cd /tmp/chrome-stall-20261203/harness

timeout --signal=TERM --kill-after=8s 360s \
  ~/.local/bin/runtime-test --allow-gpu /dev/dri/renderD128 -- \
  env BENCH_LABEL=repeat-multi TEST_CYCLES=60 TEST_PASSIVE=85 \
  TEST_PAUSE=.15 TEST_SCALE=2 TEST_WIDTH=2880 TEST_HEIGHT=1800 \
  TEST_OVERVIEW=1 TEST_MULTI=1 TEST_SHOTS=0 \
  TEST_RUN_LOG=/tmp/chrome-stall-20261203/repeat-multi.log \
  TEST_RUST_LOG=info,domicile_compositor::frame_pacing=debug,domicile_compositor::engine_pump=trace \
  python3 run.py
```

For the static test, use a unique label/log, `TEST_CYCLES=90`, `TEST_WIDTH=1440`, `TEST_HEIGHT=900`, `TEST_STATIC=1` and omit `TEST_MULTI`. The scenario is Ctrl+L → `reddit` → Backspace → `t option1` → Ctrl+A → `reddit` → Down, Down, Up → Escape, with alternating tab switches. The pointer also crosses the tab area. In the two-window run it changes focused windows every five cycles. No Enter navigation is used.

For the **induced control only**, use a unique label/log, `TEST_CYCLES=1`, `TEST_PASSIVE=5`, `TEST_WIDTH=1440`, `TEST_HEIGHT=900`, `TEST_FAULT=native-gpu-stop`, and omit `TEST_STATIC`, `TEST_MULTI` and `TEST_OVERVIEW`. It pauses only the CDP-identified native GPU process after verifying its private-profile argument. It does not stop the Domicile engine GPU process.

The log's `PRIVATE_RUN` line names the output directory. Analyze its Wayland trace and receipts with `python3 analyze.py <output-directory>`. This analyzer calculates request-to-done lifetimes; it does not infer a hang from a half-second unchanged RAF counter. Static and shell-obscured windows make such samples normal. Raw stderr combines Chrome's Wayland clients, so callback figures are protocol-parser observations, corroborated by the independently logged compositor events, not optical presentation measurements.

The final harness adds workload options and executable overrides as this investigation evolved. `executed-run.py` in the successful control directory records that run's actual source; the manifest hashes the published artifacts, not an invented identical-source history for all runs.

## What to collect on a real recurrence

Use an owned profile and keep native-browser and embedded-engine evidence distinct:

1. Record the last native surface commit/frame request, matching callback/presentation events, and the engine's `FrameDone`/`Presented` events for that same app. The supplied logs expose these boundaries without changing source.
2. Record Chrome page timer/DOM progress, RAF progress, and a composite screenshot. The control demonstrates why DOM progress or promptly answered callbacks alone cannot establish that the pixels are current.
3. Capture native Chrome **browser and GPU** process stacks/Perfetto state as well as the Domicile engine/compositor. `domicile trace --seconds 15 <file>` captures the embedded engine; a separate native-Chrome trace is needed to distinguish a native GPU/commit stall from an embedding/presentation stall. Stack capture can briefly pause the process; that should be a deliberate step on the owned reproducer.
4. Capture whether the shell thinks the app is shown, its bounds, monitor and scale at the same time. A stale hidden/shown state needs different evidence from a client that submits fresh frames that never reach the display.

Relevant source, all at the tested revision: [commit and callback extraction](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/surface_commit.rs#L265), [shown-frame callbacks and deadline](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/frame_pacing.rs#L47), [250 ms deadline](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/frame_callbacks.rs#L25), [one-second hidden-window trickle](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/held_frames.rs#L25), and [engine done/presented events](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/engine_pump.rs#L233). These are observation points, not identified faulty lines.

## Scope and retained diagnostics

Only the two completed unforced runs enter the negative result. Initial DNS-fixture failure, a run interrupted by loss of its controlling stdout pipe, and failed process-identity assertions while constructing the control are excluded. The latter stopped before sending a signal. Chrome flattens child arguments into its process-title string here; the successful control verifies the CDP GPU id against that representation instead of assuming separate argv entries.

Private system-D-Bus/portal/UPower lookups fail by design in this isolated setup; existing fontconfig and native Wayland/Vulkan startup messages remain in the logs. Errors during deliberate final process-group termination are retained too: `frame sink closed`/`engine went away` at teardown are not presented as spontaneous stalls. There were no failed compute user units after the unforced tests. No production service was restarted or Zenbook window manipulated.

All published pixels and protocol content come from the owned fixture. No Chrome profile directory or actual-user capture is included. `sha256.json` covers the dataset, harness and this report. The temporary experiment source and raw profile caches remain outside the repository.
