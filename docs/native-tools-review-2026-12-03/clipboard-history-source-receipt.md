# Persistent local clipboard history + native SQLite replication source

Qualified source: `2746609ad15cd0a9ca258b6d24599552d66598f2`, branch
`feat/clipvault-native-history-20261203`, based on current `origin/main` c8cfe3a3.
Pushed normally. Authenticated GitHub account checked as `mecattaf` before the
push; resulting commit author and committer both verified `mecattaf` through
`gh api`. No connected-app write or global credential switch.

## What the branch adds

- Clipvault 1.3.0 source package linked to the fleet's patched SQLite 3.53.3.
  The upstream source package passes its 24 tests; no source fork needed.
- Client-only `wl-paste --watch` bound to native `graphical-session.target`,
  persistent whole application directory, full unpruned local history and
  explicit 32 MiB accepted-item cap. Native CLI environment carries the same
  policy in fresh logins; services also pass it explicitly.
- A small local pending/claim handoff, with its flock fd inherited through the
  actual native writer so parent death cannot reorder commit and snapshot.
- Native SQLite replication over a dedicated SSH command and native systemd
  path/restart supervision. No recurring timer, history refresh loop,
  per-entry ledger, conflict resolver or custom database protocol.
- NAS receives current pinned unstable `sqlite-rsync` 3.53.3 and a Tom-owned
  0700 replica directory. NAS stable's 3.51.2 is not used for this new route.
- Native history list/restore and delivery controls are documented in
  `docs/clipboard-history.md`. Domicile picker integration remains separate.

## Actual generated-unit proof

Compute `/nix` had 441–442 GiB free before each build. Tests ran only on
strix-coordinator through target `runtime-test --allow-kvm`, inside a disposable
NixOS test VM with private SSH keys generated only in that VM. No credential
copy, client contact, activation, real clipboard/history access, live core or
user-manager restart.

**Final 11-subtest run passed in 45.33 seconds.** Native Clipvault and native
SQLite over loopback SSH left 23 byte/logical-row matching origin/replica
entries after 12 transfer attempts.

1. Generated watcher inherits native session environment, stops with its
   target, restarts with a new environment. The Wayland executable is replaced
   by an environment recorder for this lifecycle test.
2. An initial ignored whitespace copy creates neither origin nor stuck pending.
3. An accepted one-byte copy during offline failure is delivered after recovery
   without another copy, with bounded native restart delay.
4. Sixteen concurrent captures finish during paused transfer and all reach NAS.
5. A new copy after snapshot but before worker exit survives the older claim.
6. Kill only Python capture parent while actual native Clipvault waits on FIFO
   input: native PID retains `capture.lock` fd and the lock is not acquirable;
   once input finishes, commit and replica catch-up include that payload.
7. A claimed-only interrupted job catches up after actual VM reboot.
8. Missing origin fails, retains pending state and does not change existing
   replica bytes.
9. Markerless manual/startup catch-up includes direct native CLI mutations.
10. Explicit sensitive/cleared selection state does not erase durable history.
11. Origin directory/database modes are 0700/0600, path remains active and sync
    service does not remain failed. Deliberate stop of path+service is exercised.

The initial failed fixtures are retained: private unprivileged user manager
could not allocate cgroups (so no live manager fallback), the test driver first
omitted `allow_reboot=True`, and the first watcher fixture manually requested
the native dependency-only graphical target. Corrected fixtures use the native
session/shutdown dependency shape. No product failure/coredump was hidden.

## Open boundaries

- Source capture/replication ready does not mean installed fleet services or a
  Domicile picker repopulated after reboot. Parent owns combined client/NAS
  generation qualification; user owns later activation.
- Real wl-paste/Clipvault/Domicile coexistence was independently proven in a
  private inner-Domicile session. This VM's watcher fixture verifies the
  generated unit lifecycle, not actual Wayland copy/paste. Physical Chrome,
  browser multi-MIME/raw-image and remote-Nvim seat acceptance remains open.
- Startup means user-manager startup; an already lingered manager need not
  restart on every login. Capture markers independently deliver offline work.
- Direct native delete/clear changes replicate on next capture, user-manager
  startup or explicit sync; not instantly on every arbitrary CLI mutation.
- Full local history grows on disk; content deduplicates. No pins, total-byte
  quota or asymmetric NAS-only archive is claimed. Native oversized omission
  and image-decoding peak memory remain documented.
- Separate SSH protects hc framing but shares the laptop's physical WLAN. No
  physical radio/QoS or catch-up typing latency guarantee comes from loopback.
- NAS parent0700 is the privacy boundary; receiver database0600 is not claimed
  without an actual receiver-mode assertion.

Detailed receipt and source hashes: `clipboard-history-source-validation.json`.
Final log: `clipboard-history-vm-20261203.log`; immutable driver output:
`clipboard-history-driver-build-20261203.json`.
