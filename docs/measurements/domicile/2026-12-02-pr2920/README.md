# Actual PR #2920 source qualification

The carried fixes were tested on source head `1eb16ae432d137d30be50f35a68f852c6bde7097`. Production source was unchanged. These checks do not qualify a matching Chromium engine or hardware performance.

- `opacity/`: both real Wayland no-attach geometry repros pass. A C ABI recorder replaces Chromium and verifies opacity updates before retained-buffer submission. Only the test-client fixture patch is applied.
- `callbacks/`: actual held-frame source passes the callback regressions and 20,000-event model; included results distinguish the standalone adapters from actual crate-filter tests.
- `uploads-and-capture/`: 37 actual compositor upload assertions pass, including the carried partial-copy GLES pixel regression. Headless rendering is required by the tests, so failure to initialize it is not silently skipped. A Mesa explicit-device/software-rendering warning remains; this is not a warning-free gate. See the retained sanitized log.
- The screencopy red/green protocol evidence in that directory uses stable 69f plus a compositor-only proposal, separately from the #2920 upload tests. It must not be presented as testing #2920 engine rendering. The real v3 client observes two SHM descriptions on stable and one on the proposal.
- Engine source series is `a862bcd4f7e5…`; checked pin is `d9eba9eb0cf3…`, optimized pin is `d45f23979f04…`. The engine-series guard fails and package selection uses the older checked pin. The timestamped API snapshot records zero head checks/actions and no matching checked/optimized release tags yet.
- Stable optimized engine 3838b395 was used for the separate physical and matched-GPU baselines. It does not contain this consolidated engine series. No PR #2920 hardware timing or power claim is made.

Each subdirectory records its exact scope, reproducible harness, source hashes and qualifications. Runtime probes used isolation on compute, with only owned processes cleaned up. Missing isolated logind/PAM/rtkit diagnostics and priority denial are preserved in private opacity logs. Full workspace/optimized-engine gates and physical scanout were not run.
