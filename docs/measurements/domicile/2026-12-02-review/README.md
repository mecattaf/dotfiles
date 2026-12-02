# Domicile performance review, December 2, 2026

The performance PRs below were reviewed against their exact heads. The
Zenbook kept its November 19 build, windows and sessions. Tests ran on
strix-coordinator through its runtime-test wrapper.

| PR | Head | Result |
|---|---|---|
| 2888, partial shared-memory upload | `4e369c65ca5727ec8d328acde367b89d97777ee6` | New pixel regression; 37 upload tests pass; forcing a whole-buffer copy makes the new test fail. |
| 2890, callbacks while screens are dark | `0c491c42159dcf8bfcb5abd5886723eb4c345dac` | Five transition regressions fail on the PR; suggested patch passes all 24 focused tests. |
| 2891, opaque native windows | `fb8bd35e841d9770fda57ed1aa94743e26db221d` | A real Wayland client and compositor submit a new crop with stale opacity on a no-buffer geometry commit. |
| 2892, tiled scanout | `e284f97e739d3b9ed4e6293d9b7c480aef4c9fbf` | Passive Meteor Lake observation confirms linear buffers on all three active primary planes. |

## Partial copies

`2888-partial-copy-test.patch` adds an offscreen GLES test. It replaces one
pixel with transparency and verifies that the other three pixels survive.
It checks pixel correctness, not Intel GPU time or power. Existing PR-head
formatting fails at uploads.rs:193 under Rust 1.99.1; the contributed test
file is formatted. Full workspace Clippy and tests were not run.

## Screen sleep transitions

`2890-held-frame-transitions.patch` migrates held callbacks when visibility
changes and releases them when casting starts. The original module passes
19 existing cases and fails the five added cases; the suggested fix passes
all 24 with warnings denied. Rustfmt and whitespace checks pass. A separate
reference-queue check in `2890-transition-model.rs` also passes 20,000
deterministic transitions. Append that test module to the patched
`held_frames.rs` before compiling with `rustc --edition 2021 --test` to run it. Full
workspace, Smithay integration and Clippy checks were not run.

The failures are bounded transition defects: a cast can wait for the next
one-second trickle, and visibility changes can release callbacks while the
screen or window is still hidden. They do not invalidate the main optimization.

## Opacity on a retained buffer

`2891-opacity/` contains the real Wayland/compositor reproduction, an engine
ABI recorder, traces and a suggested fix. Both geometry directions fail on
the original head and pass after opacity is updated before the retained
buffer is submitted. The nine existing opaque-region tests also pass.
The reproduction README gives commands and limits; an opaque-region-only
commit without a new submit remains a separate engine redraw question.

## Scanout and observation limits

The saved 30-second observation is ordinary activity, not a controlled
static/10 Hz workload. Hardware is Core Ultra 9 185H, i915, Linux 7.3.4,
two 2880x1800 panels at 120 Hz and a 5120x2880 output at 60 Hz, scale 2.
The active primary-plane XR24 buffers have modifier 0x0 and pitches
11520, 11520 and 20480. The bound-plane state, not the list of allocated
client buffers, establishes the scanout formats.

There is no before/after hardware result for these PRs. Offscreen tests and
an engine ABI recorder establish their stated contracts; they do not prove
physical scanout, displayed Chromium pixels, latency or power savings.

Saved JSON omits host and window PIDs in addition to the sampler's omission
of titles, URLs, terminal contents and command lines. Nix executable paths
and source hashes identify the running build. Sampler source for the early
30-second observation is retained at commit c4f10900; later observations
record their own collector SHA256.
