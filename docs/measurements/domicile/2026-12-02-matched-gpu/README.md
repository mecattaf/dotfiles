# Matched Intel/AMD GPU baseline

The same controlled 1x nested workload runs on real Intel and AMD GPUs with the stable optimized engine. Results point in different directions: AMD has lower renderer/GPU-process task p95; Intel has lower submit-to-presentation span p95. This is a baseline, not a GPU ranking.

- Source: Domicile `69f8aa8c7636cf70618ec5fdc1101c4ec274ec3d`, optimized engine `3838b3952586c35f45dcd042f90bbca7ae873fc9` (Chromium 160).
- Identical script and assets: Weston 16 GL headless 1440x900 at configured 60Hz, scale 1; two owned Kitty fixtures, 30 local synthetic app entries, fixed PNG icons/wallpaper, Inter and DejaVu fonts, private caches and D-Bus without service activation.
- Identical six-action warmup followed by 12 measured actions: two cycles of Overview show/hide, launcher open/close, workspace 2/1. Full motion and window effects are verified in both.
- Both use the declared `runtime-test` render-node-only mode. Hardware renderer, selected render FD, positive driver execution counters and owned native-fixture pixels were checked. No software fallback was accepted.
- Intel EPP is `power`; AMD is `balance_performance`. Both use the powersave governor and mains power. CPU, memory, platform and ambient work differ. Intel shares the GPU with the live desktop. AMD GPU-busy samples were zero immediately before its run.
- These are one run per machine, without randomization or confidence intervals. Shader caches start private; driver/platform caches and contention are not controlled.
- Task spans are CPU thread durations. Animation/presentation spans include waits, not GPU execution or physical input-to-photon latency. Exceeding a reference 16.67ms budget is not a measured dropped frame.
- This does not measure power, physical scanout, pre/post-update regression or PR #2920 performance. No optional 2x run was completed.

The comparison JSON contains only derived aggregate data. The workload and its original nine-file hash manifest are included for reproduction; Nix store paths identify the fleet's pinned tools. Intel and AMD proof summaries retain only allowed hardware/telemetry fields. Private traces, raw host contexts, process IDs and unfiltered logs are excluded.

## Matched 1x results

| Metric, ms | AMD Radeon 8060S | Intel Arc MTL |
|---|---:|---:|
| Renderer task p95 |1.577|2.075|
| Renderer task maximum |10.403|23.520|
| GPU-process task p95 |0.900|1.417|
| GPU-process task maximum |9.447|31.640|
| AnimationFrame span p95 |17.373|19.366|
| Begin-main-frame p95 |2.318|3.878|
| Display draw/swap p95 |0.830|1.103|
| Submit-to-presentation span p95 |49.161|32.977|

Neither run has a selected renderer/GPU thread task above50ms. That does not mean no wait above50ms: the Intel submit-to-presentation span reaches50.62ms. AMD has lower task p95 while Intel has lower presentation-span p95; a blanket platform winner would be unsupported.
