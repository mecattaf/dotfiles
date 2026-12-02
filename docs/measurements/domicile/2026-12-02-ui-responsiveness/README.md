# UI responsiveness evidence

The videos show the stock Manganese shell on the Intel Zenbook with full motion and with two motion preferences disabled. The physical A/B/A trace summaries show mixed results; this does not establish a fix or a regression.

- Measured source: Domicile stable `69f8aa8c7636cf70618ec5fdc1101c4ec274ec3d`, optimized engine `3838b3952586c35f45dcd042f90bbca7ae873fc9` (Chromium 160).
- The two reviewed 1440x900 videos and posters contain only owned synthetic terminals on the internal output. External chat content is excluded. No audio.
- Full and reduced runs use the same owned-window setup and commands. Wallpaper rotation remained enabled, so the background image changed between clips; this is an additional uncontrolled visual difference. The reduced condition changes both `theme.reduced_motion=true` and `shell_options.effects.windows=false`; it does not isolate one option.
- Videos are qualitative. Their constant-rate 60fps encoding duplicates/drops capture samples and does not prove compositor FPS or physical presentation cadence. Software scaling/encoding and ownership polling add overhead.
- A recorder-only compatibility patch accepts the first SHM offer and aligns RGB metadata with FFmpeg 8. The compositor was unchanged for the videos. Its source patch and build expression are included.
- `analytics/` contains aggregate and per-phase results plus the SQL for physical full-motion A1 (`normal2`), reduced motion B (`motionoff2`), and restored full motion A2 (`normal3`). Phase timestamps are relative; private actor payloads and process IDs are excluded.
- Each trace includes 18 preparation/measurement commands. The recorded workload contains 12 scheduled UI actions after preparation. These are native shell commands, so they bypass physical keyboard delivery. Full motion A1 ran in different processes; B and A2 share browser/renderer/GPU processes.
- `filtered-traces/` contains derived ChromeJSON gzip timelines with a fixed span-name allowlist, relative timing and pseudonymous tracks. They are filtered exports, not complete original traces.
- Frame and submit-to-presentation spans include waits. They do not measure GPU execution or hardware input-to-photon latency. Raw PipelineReporter counts may fork/backfill and are not physical dropped-frame rates.
- The internal output was configured at 120Hz and external output at 60Hz. 8.33/16.67ms comparisons are reference budgets, not measured cadence. No Niri/Sway comparison was captured.
- One fixed-order A/B/A sequence, cache state, live GPU sharing and capture/trace observer effects limit causality. No matched pre-update trace exists. The six-PR consolidation #2920 was not the engine measured here.

`video-summary.json` gives codec/decode checks and capture qualifications. Hashes cover every published file. Raw traces, private host contexts, original actor logs and unfiltered logs remain private.

## Physical trace summary

These are whole-trace software spans, not optical latency or compositor FPS. Use the per-phase JSON for action attribution.

| Metric | A1 full | B reduced + effects off | A2 full |
|---|---:|---:|---:|
| Renderer task p95, ms |2.305|1.944|2.041|
| Renderer task maximum, ms |47.582|137.229|55.278|
| GPU-process task p95, ms |1.422|1.432|1.330|
| AnimationFrame event count |370|210|404|
| Submit-to-presentation span p95, ms |111.747|158.020|113.801|

B has fewer animation events, but not lower latency throughout. Its first launcher path includes an expensive forced layout/font-matching sequence after restart. A1's70ms GPU-process task occurs after the actor finishes and is not assigned to Overview. In A1's first Overview-show window, animation spans reach123.205ms and submit-to-presentation spans reach250.550ms. These are attributed software waits/work, not physical input-to-photon measurements.

The user expects full-motion Manganese to feel immediate and fluid, using prior Sway/Niri experience as the subjective baseline. No matched Sway/Niri capture is supplied. Reduced motion is an acceptable local workaround, not a resolution of the full-motion expectation.
