# Native Chrome autocomplete: query edits distort the popup

An owned, isolated test reproduces native Chrome autocomplete stretching/clipping and compression on the latest deployed upstream pair. Chrome still reports a visible popup and changes its selected index. The evidence points toward a source/destination-size consistency problem in the desynchronized subsurface path; the actual engine box was not traced, so no root cause or fix is claimed.

Only fresh, fully synthetic-profile screenshots are published. All options were generated for the test. Actual user suggestions, history, accounts, browser captures and recordings remain private.

## Versions and behavior

| Version tested | Context and observed behavior |
|---|---|
| Stable source `69f8aa8c7636cf70618ec5fdc1101c4ec274ec3d` + optimized engine `3838b3952586c35f45dcd042f90bbca7ae873fc9` | Earlier physical Zenbook capture: suggestion rows briefly compress to about 70% of normal height; address input also clips. Only this aggregate historical observation is provided. No actual-user image is published. |
| Latest clean upstream main `a7bd6e7092fd1a7ad32a59d31f80a4881042e234` + selected checked engine `1ceb647b0beda0ed2c956786c12e3b8772438b99` | Actual current client deployment, independently verified after refresh. The user reports improvement overall, but a query edit can leave the address/first result updating while the suggestion list is missing. This report is not a measured new regression. |
| Same latest pair, fresh owned synthetic test | Ctrl+L → query → Backspace → replacement text produces vertically stretched content in a shorter box, with lower content clipped. Replacing the whole query then produces compressed content. Three reviewed crops below show the actual result. |

Native Google Chrome is `157.0.8103.78`; Domicile's embedded Chromium is `160.0.8179.0`. The latest pair's engine-series guard passes with series `d9eba9eb0cf3a2f32f5f936fe8eccea079a9e488cc221cf1243c78d2ed3391b0`. No local Domicile performance patch was applied. This is separate from the still-open consolidated PR #2920 and establishes no new-engine hardware/power gain.

The owned test uses Intel Arc MTL/Mesa 26.1.5 hardware rendering, Weston 16 headless GL, a 1440×900 scale 1 nested viewport, stock Manganese with controlled assets, `theme.reduced_motion=true` and `shell_options.effects.windows=false`. It does not connect to the physical desktop or an existing browser profile.

## Reproduction and screenshots

The harness creates a new bookmark-only profile containing four generated `example.test` bookmarks; the initial capture shows the search row plus three bookmarked options. External DNS is blocked. Before any navigation or pointer crossover, with the pointer parked outside the popup:

1. Focus the owned omnibox once with Ctrl+L and type `reddit`: the search row and three generated options are visible.
2. Press Backspace, then type `t option1`, producing `reddit option1`: the popup becomes shorter, but its content stretches vertically and clips below.
3. Press Ctrl+A and type `reddit`: four rows return with vertically compressed content and address-input clipping.

Native key commands do not refocus before each edit or arrow. Screenshots are taken before their corresponding Chrome browser-UI DOM sample. The [executed owned harness and reproduction instructions](harness/REPRODUCE.txt), including immutable package paths and licensed/static assets, are included.

Before editing:

![Latest owned synthetic popup before editing](latest-before-edit.png)

After Backspace and replacement text:

![Latest owned synthetic popup stretched and clipped after query edit](latest-after-backspace-edit.png)

After full query replacement:

![Latest owned synthetic popup compressed after full query replacement](latest-after-full-replacement.png)

These are identical 1216×226 crops at x128,y110 of original 1440×900 screenshots, without resampling. `reviewed-crop-provenance.json` records source/output hashes. No recording or video timing is used for the latest repro.

## What the semantic and protocol evidence establishes

All 104 original run files had their byte counts and SHA256 hashes independently verified. The published `latest-derived-facts.json` contains allowlisted measurements only; native object/process IDs, input serials, original timestamps, profile text, URLs and raw logs are excluded. The separately retained, reviewed harness hash is explicitly distinguished from the original run manifest.

- Chrome's popup DOM reports **visible** throughout the initial edits. Its row count/content height changes 4 rows/170 px → 2 rows/90 px → 4 rows/170 px. The edit selection is 0; later arrow controls update 1→2→1 in both pointer crossover directions. These samples support functioning keyboard/semantic selection while the pixels are wrong; DOM reads occur after screenshots and are not atomic with them.
- The autocomplete child is a **desynchronized `wl_subsurface`**, not an `xdg_popup`. No viewport `set_destination` is observed. It remains mapped through the initial distortion; its first null-buffer attachment/role destruction occurs later, 7.44194 s after child-role creation, during close/reopen.
- The relevant buffer/viewport sequence is below. Buffer allocation height can exceed the viewport's logical extent; it must not be interpreted as the visible popup height by itself.

| Relative seconds after child-role creation | Backing buffer | Viewport source | Derived logical child size |
|---:|---|---|---|
|0.049673|1236×89|unset|1236×89|
|0.228116|1236×768 pooled|1236×258|1236×258|
|1.150468|1236×258|unset|1236×258|
|1.200874|same 1236×258 extent|1236×178|1236×178|
|1.817440|1236×258|unset|1236×258|

The logical heights 258/178 correspond to DOM heights 170/90 plus 88 pixels of browser framing/shadow. Sampling 178 source rows into a stale 258-high destination would stretch by 1.44944; sampling 258 into 178 would compress by 0.689922. Those ratios fit the kind of distortion visible here. **The actual engine destination box/crop at each image was not instrumented**, so the ratio match remains an investigation lead.

An earlier latest-version trial with fallback-font diagnostics also observed a fully absent list after navigation, while omnibox choices followed 1→2→3→2→1→2 and Enter reached generated option 2. Its initial trial displayed all highlights correctly. Fixed order, intervening blocked-host navigation and font setup are confounders; `initial-nested-metrics.json` preserves the qualified observations. Neither that trial nor the fresh test establishes pointer hover as the cause or proves a separate persistent missing-highlight defect.

## Actual source path and next invariant to check

The source audit is on exact main a7bd. Committed viewport/mapping state updates `LastBuffer`, then publishes the child in [`surface_commit.rs`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/surface_commit.rs#L268). [`Viewport::from`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/viewport.rs#L27) makes source-only viewport extents determine logical size.

After publication, [`show_the_subsurfaces`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/surface_commit.rs#L541) updates the desynchronized child's parent rectangle from `LastBuffer.logical_size`, through [`children_of`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/subsurfaces.rs#L216) and [`set_children`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/engine_session.rs#L1032), then redraws the parent.

Engine [`SubmitNow`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/engine/src/components/domicile/engine/domicile_engine.cc#L375) samples crop UV into its selected `shown.size` box. Parent [`AppendChildren`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/engine/src/components/domicile/engine/domicile_engine.cc#L475)/[`EmbeddedIn`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/engine/src/components/domicile/engine/domicile_engine.cc#L270) subsequently requests the new child size; [`OnSurfaceEmbedded`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/engine/src/components/domicile/engine/domicile_engine.cc#L515) queues the new box/configure asynchronously. [`engine_pump`](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/compositor/src/engine_pump.rs#L151) flushes waiting frames on configure and then skips toplevel configure handling for subsurfaces; it does not explicitly remap a frame already shown at the older box here.

The next invariant to trace is whether a child's sampled source rectangle/logical viewport and the engine destination box belong to the same committed generation, including when a source-only viewport changes before the parent embedding catches up. A one-generation stale destination could explain the observed inverse scale factors, but that ordering has not been observed in an engine-box trace or proven by a deterministic compositor/engine test. No production fix or candidate patch is supplied. The earlier exploratory `xdg_popup` pending/current-state candidate is excluded because it does not target this proven native role. `source-path-note.txt` provides the full source links and qualification.

## Limits and retained warnings

This is one nested scale 1 setup, not physical scanout or HiDPI 2 parity, and not a matched pre/post performance measurement. Synthetic bookmarks stand in for private history. Native CLI input bypasses physical keyboard delivery. Screenshot/DOM observers can affect scheduling. The fresh distortion occurs before Enter/navigation/pointer crossover, but that does not prove which component is responsible.

The standard `/etc/fonts/fonts.conf` probe and `fc-match` succeed with sans-serif rendering; the Domicile engine log has no fontconfig errors. **Owned Chrome still emits two default-fontconfig lookup warnings**, retained privately. The probe's clean stderr does not mean Chrome is warning-free or establish full physical font parity. No warning was suppressed or diagnosed as the cause.

`sha256.json` covers every published file except itself. The three crops, allowlisted facts, relative action timings and owned source are the complete public package. No actual-user capture or unfiltered host/protocol/DOM dump is included.
