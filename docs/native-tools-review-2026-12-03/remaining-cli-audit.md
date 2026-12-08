# Remaining maintained CLI/native-config audit — 3 December 2026

Read-only review of `/home/tom/mecattaf/dotfiles` at `cdf6dcc847796bee4909d83ad1a72d87aeb1fcb5`, approximately 13:59–14:16 UTC. This continues, rather than repeats, the earlier [efficiency audit](/tmp/dotfiles-efficiency-audit-20261203/AUDIT.md), [fleet review](/tmp/dotfiles-efficiency-audit-20261203/fleet-first-pass.md), and [hc-native audit](hc-native-usage.md).

The useful additions are one reproduced helper correctness bug and one source-backed native API simplification. A third, smaller media preflight opportunity has qualifications. **None is evidence for the original remote-terminal typing slowdown.** These helpers run for their own explicit operations, not for each terminal keystroke.

No project CLI, client contact, production changes, real credentials, media scans/playback, live Bluetooth changes, GitHub writes, builds, or service restarts. Two small canned-contract experiments ran on Strix through target-side `runtime-test`. Canonical's four user-created untracked executables and concurrent `home/agent-runtime-rules.md` modification were untouched. Agency implementation, hc/Nvim/clipboard lanes, and Domicile switching/layout internals remain excluded.

## Ranked results

| Rank | Finding | Confidence and scope | Minimal next step |
|---|---|---|---|
| 1 | `navidrome-scan` prints success after timeout, API failure, or a valid differently formatted still-running response | Reproduced on Strix with both Fish 4.8.1 and exact NAS Fish 4.7.1; canned responses only | Use curl's native failure/encoding controls, validate Subsonic status and parse the JSON boolean. Consider existing native `navidrome scan` separately with the service's exact config. |
| 2 | Audio route enumeration starts one `bluetoothctl` plus one `bluetoothctl info` per paired device | Source-confirmed N+1 process/API pattern; BlueZ 5.86 already exposes all required device properties through one native ObjectManager snapshot | Replace the discovery read with one D-Bus snapshot; retain paired routing/reconnect policy and parity tests. No new daemon. |
| 3 | `music-acquire --no-capture` still probes capture by SSH; legacy alias can select self-SSH on the coordinator | Real `prepare()` reproduced with mocked process boundary. Disabled-stage capability reporting may be deliberate. Default package is on NAS, so self-SSH is conditional | Decide whether disabled-stage provenance requires the probe. Align canonical host/default documentation in a later media cleanup. |

## 1. Scan helper can certify a scan that did not complete

Source: [navidrome-scan.fish](https://github.com/mecattaf/dotfiles/blob/cdf6dcc847796bee4909d83ad1a72d87aeb1fcb5/home/dot_config/fish/functions/navidrome-scan.fish#L34).

The `startScan` response body is discarded at line 34, and curl's default treatment of HTTP error codes is unchanged. The subsequent curl at line 40 does not have its exit status checked. Line 41 looks for the exact text `"scanning":true`; every non-match becomes `no`. Lines 43–45 consequently print `Scan complete` and return zero. Failure to fetch status is converted into success rather than uncertainty.

This is also brittle for perfectly valid JSON formatting. The semantic value `"scanning": true` contains a space and is interpreted as stopped. This fixture establishes the parser defect; it does not claim the pinned Navidrome normally pretty-prints this response.

| Canned server/transport result | Actual helper outcome on Fish 4.7.1 and 4.8.1 |
|---|---|
| Successful start, `scanning:false,count:123` | Correctly completes with count 123 |
| Status request times out, curl exit 28 | Exit 0; `Scan complete`, empty count |
| Status API returns `status:failed` | Exit 0; `Scan complete`, empty count |
| Start API returns `status:failed`, later status is stopped | Exit 0; `Scan complete` |
| Valid pretty JSON says `scanning: true` | Exit 0; `Scan complete`, empty count |

The official [Subsonic API contract](https://www.subsonic.org/pages/api.jsp) distinguishes API success/failure in the response envelope and requires URL encoding for parameters. A successful HTTP transfer alone is not API success. The helper specifies protocol 1.16.1; the scan methods predate that version. The evaluated NAS package is Navidrome **0.63.2**, NAS curl **8.21.0**, NAS Fish **4.7.1**; initial Strix Fish was **4.8.1**.

The small correction is to preserve the existing generous cold-start timeout, use native `curl --fail-with-body --show-error --get --data-urlencode`, check each transfer result, then parse the response's success status, scan boolean and count using an existing JSON parser such as jq. curl's failure option catches HTTP errors; it does **not** by itself catch an HTTP-200 Subsonic error. Do not invent a retry framework or infer completion from an absent field. [curl option documentation](https://curl.se/docs/manpage.html#--fail-with-body).

There is an even more native option worth knowing about: **the pinned 0.63.2 binary already implements `navidrome scan`, including `--full` and targeted scans, and waits for scanner progress**. Its [exact pinned implementation](https://github.com/navidrome/navidrome/blob/v0.63.2/cmd/scan.go) opens the configured datastore and invokes the scanner directly. That could eliminate HTTP authentication and shell polling for a NAS-local manual scan. It is not a drop-in command to run without the service's exact config/data folders and concurrent-server qualification: the existing wrapper intentionally wakes the socket-activated service and asks that instance to scan. No database or live scanner experiment was run here. The service runs as Tom (`hosts/nas/media.nix:171`), so the concern is configuration/concurrency behavior rather than an invented requirement for another privilege mechanism.

Existing deliberate media guarantees remain intact. [media.nix](https://github.com/mecattaf/dotfiles/blob/cdf6dcc847796bee4909d83ad1a72d87aeb1fcb5/hosts/nas/media.nix#L179) explicitly disables **all** automatic scanning (`Scanner.Enabled=false`, schedule off, startup off, watcher wait zero), so this is not a newly discovered background scanner waking the HDD. The bug affects the trustworthiness of a manual `mscan` result.

Evidence:

- [Exact standalone-function fixture](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/probes/probe-navidrome-scan.py).
- [NAS Fish 4.7.1 results](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/navidrome-scan-nas-fish471-results.json), [log](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/navidrome-scan-nas-fish471.log).
- [Strix Fish 4.8.1 results](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/navidrome-scan-contract-results.json), [log](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/navidrome-scan-contract.log).

The full inspected standalone function was staged, with only its credential path replaced by a private dummy fixture. A private fake curl returned canned responses. The harness asserts the private bwrap PID namespace and absent live user-manager socket. It contacted no server, read no real secret, and triggered no scan. These are behavioral contract proofs, not service performance measurements.

## 2. One native Bluetooth snapshot can replace N+1 CLI probes

Source: [audio-route](https://github.com/mecattaf/dotfiles/blob/cdf6dcc847796bee4909d83ad1a72d87aeb1fcb5/home/dot_local/bin/audio-route#L23), evaluated client BlueZ **5.86**.

`paired_airpods()` first executes `bluetoothctl devices Paired`, then executes `bluetoothctl info ADDRESS` once per paired device. It needs the extra information because renamed AirPods should retain their product identity; blindly filtering display names would lose a deliberate feature. For N paired devices the discovery leg therefore starts N+1 Bluetooth subprocesses, in addition to the one PipeWire graph snapshot. Each process has a six-second timeout; this is a worst-case bound, not a measured UI pause.

BlueZ already exposes Paired, Address, Alias/Name and optional Modalias on `org.bluez.Device1`. The D-Bus ObjectManager returns all objects/interfaces/properties in one method call, including disconnected paired devices. A native boundary such as this is enough for the discovery data:

```text
busctl --system --json=short call org.bluez / org.freedesktop.DBus.ObjectManager GetManagedObjects
```

The proposal is one bounded snapshot, parsed by the existing Python helper, preserving Alias semantics, optional Modalias handling, the Apple product table, unknown-model name fallback and unavailable-radio fallback. It does not need a resident Bluetooth watcher. This exact busctl call is source-supported, not runtime-qualified against the Zenbook bus.

Primary contracts: [BlueZ Device1 at pinned 5.86](https://github.com/bluez/bluez/blob/5.86/doc/org.bluez.Device.rst), [BlueZ adapter at 5.86](https://github.com/bluez/bluez/blob/5.86/doc/org.bluez.Adapter.rst), [D-Bus ObjectManager](https://dbus.freedesktop.org/doc/dbus-specification.html#standard-interfaces-objectmanager), [busctl](https://www.freedesktop.org/software/systemd/man/latest/busctl.html).

The rest of the route wrapper serves requirements that a generic `wpctl set-default` does not replace: coordinated input/output selection, laptop speakers plus the preferred camera microphone, explicit paired-device connection, waiting until connected Bluetooth nodes appear in PipeWire, and resolving volatile PipeWire IDs again before use. Preserve those. Existing parity coverage in `tests/audio-control/test_audio_control.py` is the appropriate place to qualify a later one-snapshot implementation. No audio or Bluetooth operation was executed during this review.

## 3. Small media-preflight opportunity, with important qualifications

Source: [LiveBackend.prepare](https://github.com/mecattaf/dotfiles/blob/cdf6dcc847796bee4909d83ad1a72d87aeb1fcb5/pkgs/music-acquire/music_acquire/backend.py#L193), package **2026.08.13** (`pkgs/music-acquire/default.nix:22`).

`prepare()` probes the capture host before constructing its `capture_info` result. The `no_capture` flag is applied to `requested` and `available` at lines 225–237, but does not gate the preceding SSH availability probe at lines 196–217. `--no-capture` can therefore incur a remote connection and up to the configured probe timeout for a stage it will not use. The current snapshot is also provenance, so explicitly retaining disabled-stage availability could be a valid choice; clarify that requirement before removing it.

The default capture host remains `strix` (`backend.py:115`; `cli.py:542,584`). [ssh.nix](https://github.com/mecattaf/dotfiles/blob/cdf6dcc847796bee4909d83ad1a72d87aeb1fcb5/home/ssh.nix#L7) deliberately maps that compatibility alias to `strix-coordinator`, so this is **not** an unreachable-host bug. However, the local/remote branch compares the raw target spelling against `socket.gethostname()`. If acquire is manually run on `strix-coordinator` with its default alias, it self-SSHes; the canonical target spelling selects the already implemented local branch. Normal declarative installation is NAS brain-only (`home/home.nix:367`), so this is a conditional portability inefficiency, not today's normal NAS route.

The README additionally still says `worker` is the default (`pkgs/music-acquire/README.md:23`), while the implementation says `strix`. A small configuration/docs alignment is sufficient; do not build a discovery layer. Keep acquisition/fingerprint/manifest evidence, and do not replace their distinct guarantees with a generic yt-dlp archive.

The [pure-boundary fixture](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/probes/probe-music-capture-routing.py) imports the actual prepare method in an isolated Strix runtime, supplies missing private cookie paths, and records subprocess requests through a fake boundary. [Three cases passed](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/music-capture-routing-results.json): disabled capture still requests SSH; canonical hostname plus legacy alias requests SSH; canonical hostname plus canonical target requests local systemctl. No remote request, media operation, credentials, or service access occurred. This proves branch selection, not elapsed runtime cost.

## Coverage and deliberate non-findings

The tracked bin inventory has **46 entries, including 38 top-level executables**; nvim Lua support and `.gitignore` account for the remainder. The inventory includes explicitly excluded agency/desktop/hc lanes; it is not a claim that every one received a full semantic audit. Selected maintained packaging and Fish functions were reviewed alongside it.

| Area / entrypoints | Coverage | Disposition |
|---|---|---|
| `navidrome-scan.fish`; Navidrome settings | Full helper + pinned API/CLI contract; isolated canned proofs | Confirmed result-handling bug above. Explicitly disabled automatic scanning is intentional. |
| `audio-route`, `imagine-audio-control` | Discovery/routing implementation and typed dispatcher | Native snapshot candidate above; paired input/output policy retained. |
| `music-acquire` package/defaults, prepare and capture dispatch | Selected acquisition/preflight paths + isolated boundary proof | Small qualified finding above; evidence/verification retained. |
| `desktop-open`, `desktop-web`, routing-live wrapper | Inspected dispatch and native exec argv | Already delegates to GIO / Chrome with explicit browser/profile policy. Domicile/opening design and remote HTML behavior belong to other lanes; no speculative rewrite. |
| `theme` | Selected native reload and gsettings hooks | Multiple consumers have separate settings/reload contracts. No proven redundant background work. Harness/agency theme implementation excluded. |
| `resume-pdf` | Export invocation + layout constraints + primary Chromium source | Preserve tuned print layout. Headless Chrome already creates a unique temporary profile when none is supplied; adding a custom profile wrapper to avoid imagined live-profile collision would duplicate native behavior. |
| `artifact-render` package | Native Pandoc snapshot arguments, local resources and vendored Mermaid | Already uses the native self-contained route. Offline/local rendering guarantee is deliberate. No HTML/frontend modification. |
| `journal-day` | Selected active-session/cwd and date guards | Extra checks enforce journal ownership/session safety. No demonstrated equivalent upstream flag replaces them. |
| `recording-transcript-stage`, `call-diarize-*`, call dispatch | Selected manifest/transfer boundary plus previous fleet report | Durable staging and atomic result publication retained. Earlier fresh-target checksum finding is already known, not counted again. |
| `downloads-mirror` helper and systemd path integration | Selected watcher, argv, transfer and disconnect paths | Uses native rsync with protected args, resumable partials and retained overwritten files. No polling daemon newly introduced; client-to-NAS notification triggers a bounded NAS pull. No client contacted. |
| `speech-session` playback; selected `qwen-speech` mechanics | Selected queue/call gate/process boundaries and earlier audit | Whole-WAV queue vs streaming is an intentional compatibility/safety choice. No assertion that an 80ms playback-only poll consumes idle client resources. `speak-clipboard` native transfer is already the hc lane's finding. |
| `fleet-exec` | Transport/exact argv/failure boundary | Known-host/no-fallback/no-credential-copy restrictions are deliberate, not excess SSH complexity. |
| `utility-model` | Selected model translation, bounded request/output | Already forwards to Gufo; no local NAS inference server or new daemon found. |
| `land` | Selected manifests, preserved Git metadata, preflight and hash checks | Evidentiary/secret guarantees justify scans and hashes; do not replace with a shallow copy. |
| `util-row`, `util-sampler`, `pomo` | Selected process budgets/explicit invocation/time loops | Manual/request-scoped utilities; no demonstrated continuously refreshing laptop workload. No new optimization promoted without measurements. |
| Git in `home/home.nix:209` | Typed config and credential helper inspected | Native gh credential integration and LFS are intentional. No evidence that global fsmonitor/cache switches are a safe fleet-wide win. |
| Fish prompt, Starship, Atuin, Huion | Previous audit + prepared PR829 boundary inspected | Native prompt/Atuin removal/Huion disable are already handled by their prepared change. Not recounted as new findings. |
| Existing PR826 terminal transport / PR818 Nvim | Prepared diff inventory only in this lane | Dedicated agents own hc/Nvim behavior and testing. No concurrent code edits or duplicate testing. |
| Old `music-download` | Entry inspected for provenance only | Prior audit already noted the older Alacritty/MP3/aria2 path; actual usage unknown. Do not delete it based on suspicion. |
| `paper-daemon`, handwriting packages, fontbuilder, hardware/GPU wrappers, fleet status internals | Deferred beyond narrow inventory/previous-audit references | No fresh high-confidence finding from this bounded pass. Their full correctness/performance audit is not claimed. |
| Agency/project/CRM/mail/Claude/seat/zen wrappers, Domicile layout/switching, user untracked bin programs | Excluded or other dedicated lanes | Explicit user/task boundary. Neither implementation nor credentials examined. |

The primary Chromium countercheck is [headless-mode profile setup](https://chromium.googlesource.com/chromium/src/+/a3dafb8/chrome/browser/headless/headless_mode_util.cc); a [June 2026 upstream change](https://chromium.googlesource.com/chromium/src/+/d36b68b0069543d7ca14bc77239e51a4aef4d2b9) adjusts its default temporary-profile location while retaining separation. This is a useful example of the requested heuristic: check what the native tool already guarantees before adding another wrapper.

No implementation was made. Any later change should be a small reviewable helper/config patch with contract-level qualification, not an additional fleet service.
