# Remaining Nix and service audit — 2026-12-03

This read-only pass found an unnecessary Tailscale startup wait, one unavailable journal maintenance workflow, one duplicated battery-setting unit, and a hostname mismatch in CA policy. Native rollback overlap was also investigated, but it does not yet satisfy the current recovery helper's guarantees. None is evidence for the original steady-state typing delay. The Tailscale finding affects boot/switch latency, while the journal issue affects reliability and retention.

No source changes, activation, daemon restarts, actual rollback, Zenbook connections, builds, model inference, or credential copying occurred. Runtime fixtures ran on Strix through `runtime-test`. GitHub was not written. The canonical checkout contained concurrent work belonging to others; its observed HEAD was `cdf6dcc847796bee4909d83ad1a72d87aeb1fcb5`. This is a review snapshot, not an assurance that every later commit has been audited.

## Ranked findings

| Priority | Finding | Evidence | Recommended disposition |
|---|---|---|---|
| 1 — simple native replacement | Tailscale waits for the NAS peer even though no current preference needs a peer | Exact pinned CLI accepted all three hosts' static preference sets while unenrolled, offline, and with zero peers | Remove the extra pre-wait, or gate it only on a future nonempty peer-selected exit node; qualify a boot/switch before deployment |
| 2 — reliability, deferred | Journal archive and its stated upload-liveness check exist on no host | Nix eval on NAS and coordinator; contradictory module role gate | Carry into the deferred NAS/journal pass; determine correct ownership and credentials together |
| Investigated, not replacement-ready | Native rollback overlaps with part of `rollback-offline`, but performs extra Nix lookups | Installed 26.11 interception fixture tolerated absent config; `--offline` is not forwarded to the two lookups | Preserve the helper's zero-evaluation/network promise; do not treat this as an achieved simplification |
| 4 — small cleanup | Charge threshold is declared twice: native asusd configuration and a sysfs oneshot | Exact pinned asusctl 6.3.8 source applies the declared threshold at startup | Remove redundant unit only after an authorised client boot/AC-replug check; negligible performance benefit |
| 5 — conditional correctness | System trust still names `strix`; browser trust names `strix-coordinator` | Source plus evaluated system certificate lists | Decide whether retained private CA is still required, then align or retire both paths together |

### 1. The NAS-netmap wait is unnecessary for current Tailscale preferences

`modules/fleet-transport.nix:68–118` adds a custom `ExecStartPre` that waits for `BackendState=Running` **and the NAS DNS name to appear in the peer map**. It has a 120-second deadline. `NeedsLogin`, `NeedsMachineAuth`, and `Stopped` take the shorter five-poll exit. The wrapper is attached at line 154.

That wait addressed a real historical failure: resolving the named exit node `nas` before Tailscale had a network map. Current policy explicitly selects no exit node. Client/coordinator pass `--exit-node=` to clear an old choice; remaining flags are static preferences. NAS advertises routes instead of selecting a peer. The source comment already acknowledges this change but retains the wait.

The exact pinned NixOS module already orders its native `tailscaled-set` unit after `tailscaled.service` and invokes `tailscale set` with `extraSetFlags`. The exact pinned Tailscale 1.98.8 implementation only resolves an exit-node peer for a nonempty selection. Sources: [pinned NixOS module](https://github.com/NixOS/nixpkgs/blob/7687e73ff4391c39d61e37f5628756e47bfb0cdf/nixos/modules/services/networking/tailscale.nix#L237), [Tailscale 1.98.8 set implementation](https://github.com/tailscale/tailscale/blob/v1.98.8/cmd/tailscale/cli/set.go).

**Strix fixture:** a fresh private userspace `tailscaled`, with no enrolled identity, no copied credentials, a private socket/state directory, and a nested private network namespace with no routes. Before and after every operation the backend remained `NeedsLogin`; initially there were zero peers. Each of the current coordinator, client, and router flag sets returned zero and persisted the expected hostname, DNS, route, SSH, and advertisement preferences. Router advertisements included `0.0.0.0/0`, `::/0`, and `10.42.0.0/24`.

This proves applying these preferences does not need the NAS peer or an authenticated/running backend. It does **not** prove usable connectivity, route approval, DNS operation, or exit routing on a real enrolled device. No actual fleet preference was changed. The private daemon was terminated and its temporary state removed.

Recommended change: rely on native `extraSetFlags` and native service ordering. If a future policy selects a nonempty exit-node name, reintroduce a guard specifically for that name. Keeping an independent timeout on the native command is reasonable. A currently healthy boot may incur almost no wait; the unnecessary cost appears during missing-peer/offline conditions and can reach the configured 120 seconds. It is not a continuous typing-path cost.

Receipts: [JSON](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/tailscale-static-prefs-strix.json), [fixture](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/probes/tailscale-static-prefs-strix.py). The fixture was invoked through `fleet-exec … runtime-test -- bwrap --unshare-user --unshare-net … python3 -c …`. An earlier attempt to use `unshare --net` inside the wrapper was denied before any daemon started; nested bubblewrap succeeded and exposed an empty routing table.

Follow-up exact-pin qualification: client/coordinator use 1.98.8; NAS uses stable 1.98.10. The latter was tested separately with the same private offline fixture and all three flag sets passed as well. See [1.98.10 receipt](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/tailscale-static-prefs-nas-1.98.10-strix.json). A source-only fix is now pushed on `fix/tailscale-native-set-20261203`; [branch/SHA/validation](tailscale-native-set-fix.md) records it. No activation occurred.

### 2. Journal archive is role-gated away, with a second credential mismatch to resolve

`modules/strix-compute.nix:19` imports `journal-upload.nix`. That is the only import of this module. However, `modules/journal-upload.nix:89` declares `journal-archive` only when `myFleet.has "brain"`. The coordinator has only the compute role; NAS imports a separate receiver module.

Successful evaluation returned:

```json
coordinator: {"archive":false,"upload":true}
nas:         {"archive":false,"upload":false}
```

This is not merely the absence of a schedule: the documented manual `systemctl start journal-archive` entry point is absent. NAS receiver comments at `hosts/nas/journal.nix:58` still rely on it to move rotated remote journals from NVMe to HDD. The sender excludes ordinary uploader failures from failure markers at `modules/journal-upload.nix:71`, on the explicit assumption that the archive's newest-mtime check detects sustained upload silence. That described check therefore has no declared unit to run.

Changing only `brain` to `compute` is insufficient. The archive command uses `/run/agenix/ssh-user-key` to SSH as root to NAS, while the coordinator deliberately has `mySecrets.enable=false`, compute-only roles, and no declared `ssh-user-key`. Those are current credential boundaries, not bugs to undo casually.

Recommended deferred repair: give the archive operation an owner compatible with current storage and credential policy, retain the NVMe active-journal/HDD rotated-journal split and liveness result, and keep it manually callable without inventing a scheduler. A NAS-local operation is a candidate for that later design review, not a change made here. Inspect actual backlog, previous archive state, and any external caller during the dedicated NAS pass. No archive was run and no NAS filesystem was probed by this lane.

### 3. Native rollback has partial overlap, but is not equivalent to the offline helper

The coordinator evaluates and currently runs `nixos-rebuild-ng-26.11`. The custom helper in `modules/rollback-offline.nix` wraps profile rollback plus the selected generation's `switch-to-configuration`. Its warning is correct for **plain** `nixos-rebuild switch --rollback`: the native CLI still tries to rebuild/reexec itself before processing the rollback.

The documented native `--no-reexec` flag disables that first step. In the exact pinned implementation, `--rollback` then bypasses the system build. `--no-flake` performs only tolerated classic file lookups before that path. [Pinned native manual](https://github.com/NixOS/nixpkgs/blob/7687e73ff4391c39d61e37f5628756e47bfb0cdf/pkgs/by-name/ni/nixos-rebuild-ng/nixos-rebuild.8.scd), [native dispatch](https://github.com/NixOS/nixpkgs/blob/7687e73ff4391c39d61e37f5628756e47bfb0cdf/pkgs/by-name/ni/nixos-rebuild-ng/src/nixos_rebuild/__init__.py), [native rollback path](https://github.com/NixOS/nixpkgs/blob/7687e73ff4391c39d61e37f5628756e47bfb0cdf/pkgs/by-name/ni/nixos-rebuild-ng/src/nixos_rebuild/services.py).

A Strix fixture imported the installed package and ran:

```text
nixos-rebuild switch --rollback --no-reexec --no-flake --offline
```

Every subprocess was intercepted. Both `nix-instantiate --find-file nixos-system` and `--find-file nixpkgs` returned failure, simulating absent channels and config. Reexec, either build function, exec, and unexpected external commands were guarded to raise. The native path completed and requested precisely the tolerated lookups, `nix-env --rollback -p /nix/var/nix/profiles/system`, a systemd-presence check, and that profile's `bin/switch-to-configuration switch`.

This is a control-flow proof with no activation, not an end-to-end machine rollback qualification. **It does not establish the helper's zero-evaluation and zero-network guarantees.** Exact argument grouping places `--offline` in flake-only common flags, while both `find_file` calls receive classic build flags. The captured trace confirms neither lookup receives `--offline`. Missing-file stubs prove only that absent config is tolerated. Other `NIX_PATH` values, including flake references or remote sources, were not exercised by that fixture and can add resolution work. The native [Nix manual](https://nix.dev/manual/nix/2.34/command-ref/nix-instantiate.html) explicitly defines `--find-file` as a search through `NIX_PATH`; these lookups cannot simply be counted as absent.

Preserve the helper. Any renewed replacement proposal needs a disposable NixOS fixture with networking disabled, real fleet and invalid/remote NIX_PATH variants, and a private profile; verify resolution, daemon/cache failure behavior, boot entries, systemd invocation, and error propagation. Preserve numbered-generation and unprivileged listing interfaces. Native `list-generations` exists, but permissions/output parity is unqualified. The core profile-switch overlap is useful context, not a reason to weaken the existing recovery command.

Receipts: [trace](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/native-rollback-call-trace-strix.txt), [fixture](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/probes/native-rollback-call-trace-strix.py). The printed “Done” line in that trace is from the mocked native dispatcher; no real generation changed.

### 4. Native asusd now owns the same threshold as a custom unit

`hosts/client/default.nix:314` declares both `charge_control_end_threshold: 60` and `base_charge_control_end_threshold: 60` through the supported `services.asusd.asusdConfig` option. The pinned NixOS module delivers this as a writable 0644 configuration file. A separate `battery-charge-limit` unit at line 382 subsequently writes 60 to the same hardware sysfs threshold.

In asusctl 6.3.8, platform startup calls `reload()`, which writes the configured threshold. The current declaration therefore provides the native boot setting that the old comment calls merely an asusd cache. [Platform restore implementation](https://github.com/OpenGamingCollective/asusctl/blob/6.3.8/asusd/src/ctrl_platform.rs#L742), [startup task helper](https://github.com/OpenGamingCollective/asusctl/blob/6.3.8/asusd/src/lib.rs#L282), [daemon startup](https://github.com/OpenGamingCollective/asusctl/blob/6.3.8/asusd/src/daemon.rs#L117).

This is a good small cleanup candidate after an authorised hardware check of boot, resume, charger removal/replug, and dock swap. Preserve **both** declared thresholds at 60. The extra oneshot has negligible steady-state cost and does not explain terminal lag.

The adjacent comment that asusd only reads configuration at startup is also stale: upstream watches the file. I do **not** recommend removing `restartTriggers` on that fact alone. Exact replacement semantics matter: upstream handles an ignored/replaced-file watch by rearming it, and that does not establish that every atomic Nix activation replacement is applied immediately. The restart remains a conservative configuration-delivery guarantee pending a proper fixture.

### 5. Retained CA policy has a stale host name

`modules/browser-trust.nix:4` allows `client` and the obsolete host name `strix`. `home/browser-trust.nix:11` allows `client` and `strix-coordinator`. Evaluation confirms coordinator's system `certificateFiles=[]`, while client receives `certs/browser-root.crt`.

This is a definite scope mismatch, with conditional practical impact. Private artifact hosting has been retired; the active handwriting configuration still describes internal HTTPS, while several media front doors use plain internal HTTP. This pass did not establish that the retained certificate is the current Caddy root or that any particular request fails. It would be premature to broaden trust automatically.

At the next relevant pass, determine which current service needs this root. If needed, use the same current host policy for system trust and browser NSS import. If obsolete, retire both declarations together. Browser NSS handling should not be deleted merely because an OS trust store exists; it has a separate Chromium-local-CA purpose.

## Concrete coverage and intentional mechanisms retained

Inventory: 128 `.nix` files under the requested configuration roots: 49 modules, 48 host files, 27 home files, and four library files. This is a declaration scan plus targeted review, not a line-by-line functional qualification of all 128 files. Shell helper implementations are the separate CLI audit lane. Existing performance measurements and already qualified PRs were read as prior evidence and not rerun here.

| Area and representative files | Review depth | Outcome |
|---|---|---|
| Fleet transport: `fleet-transport`, `mesh`, `mesh-registry`, `fleet-hosts`, host role declarations | Exact pinned native NixOS/Tailscale source, cheap evaluation, isolated Strix CLI fixture | Remove unnecessary peer wait; retain known-host/argv/no-credential-copy boundaries and dormant-worker exclusion |
| Recovery/Nix: `common`, `rollback-offline`, `gc-retention`, `gc-root-reaper`, `agent-offload`, host `nix-builds` declarations | Source and pinned native dispatch; isolated intercepted rollback fixture | Partial native overlap does not meet the offline helper's zero-resolution guarantee; retain it, booted/current/good-generation retention, and zero NAS build jobs |
| Physical-client hardware: client `default`, `audio`, `airpods`, `trackpad`, `lid`, `zenbook-duo-daemon` | Targeted source and pinned asusd implementation; no client runtime contact | Duplicate battery unit candidate; current native PipeWire priorities and logind lid handling are already appropriate |
| Power ownership: client asusd/TLP/thermald and compute `power-profile-balanced` | Existing measurement history and exact ownership declarations | Preserve one owner; do not restore power daemons indiscriminately. Compute oneshot sets ACPI profile, governor, and EPP; a generic governor option alone is not equivalent |
| Mount/client storage: `library-client`, coordinator `nas-client`, `uplink-nas`, `impermanence`, `disk-floor` | Targeted declaration review and incident rationale | Keep bounded reachability, soft NFS, native automounts, measured readahead, mount guards, and disk-floor protections; no remount/test of NAS exports |
| Journals/failure reporting: `journal-upload`, NAS `journal`, `failure-surfacing`, `tripwire`, `fleet-status` | Targeted source and unit presence evaluation | Archive unit hole identified; existing bounded polling/cursor logic not a reason to purge monitors |
| HM lifecycle: `raw-dotfiles-guard`, `dotfiles-bootstrap`, `theme`, `browser-trust`, relevant `home.nix` declarations | Source review | Keep raw/store mode boundary, pre-activation guard and bootstrap's offline behavior; CA hostname drift identified |
| Secrets/login: `secrets`, `user-password`, `keyring-autounlock`, `ssh` | Declaration/ordering review only, no plaintext credential reads | Keep native systemd credential use, mutable-user recovery semantics and compute secret exclusion |
| Event-driven utilities: `downloads-mirror`, `paper`, `utility-storage`, `communications` declarations | Targeted unit wiring and package ownership review, no agency implementation | Native systemd path units already used. Quiet-hours wake timers and print receipt/validation guarantees are purposeful; no replacement watcher or scheduler proposed |
| Compute package/model declarations: `strix-ai`, `local-models`, `gufo*`, `qwen-tts`, `immich-ml`, `microvm-host`, model libraries | Package/option inventory and targeted ownership review; no GPU/inference/build/VM activity | No newly confirmed native-replacement win. Preserve demand loading, loan/hash checks, no NAS models, and full upstream packages behind CLI-only PATH exposure |
| NAS storage/network/media/discovery/printing | Inventory and existing first-pass findings; new journal mismatch only | Deeper NAS changes deferred to issue 828; do not redo router/storage/media/discovery design in this pass |
| Agency implementation, Domicile switching/layout/session internals | Explicitly excluded | Separate ongoing work; not grounds for claiming coverage or changing these mechanisms |
| Fish/Starship/Atuin/Huion, native hc route, Nvim transport | Existing qualified lanes/PRs 829, 826, 818 | No duplicate implementation or conflicting edits from this lane |

Several apparently custom pieces carry concrete guarantees that a generic replacement would lose: print queue postconditions catch historical false success; bounded NAS reachability protects against early “network online”; NAS media proxies permit HDD spindown; GC preserves actually booted generations; raw-dotfile guards prevent mixed worktree/live executable generations; asusd is deliberately the sole platform-profile owner after observed daemon races. They should be reduced only with equivalence evidence, not because they contain shell.

## Verification limits and follow-through

The strongest immediately actionable change is removal of the Tailscale peer-map pre-wait. Its proof covers static preference application offline, not enrolled networking. Journal repair remains deferred and must preserve current credential boundaries. Keep the offline rollback helper: partial native overlap is not proof of equivalent recovery guarantees. Battery and trust cleanups need their stated client/service checks when the user authorises them.

No latency figures are invented for these items. This lane measured command success and state transitions, and inspected configured upper bounds. It did not measure Zenbook typing, Wi-Fi/Tailscale RTT, compositor scheduling, or active terminal rendering, and therefore makes no causal typing claim.

All successful evaluation results and versions are collected in [remaining-nix-eval-receipts.json](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/remaining-nix-eval-receipts.json). Concurrent cheap evaluations emitted ignored Nix eval-cache SQLite contention warnings but completed successfully. No `nix build` was issued.
