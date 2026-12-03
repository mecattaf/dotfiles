# Independent clipboard source review — 3 December 2026

Final read-only review at 15:12 UTC of commit
`2746609ad15cd0a9ca258b6d24599552d66598f2`, branch
`feat/clipvault-native-history-20261203`, in
`/tmp/dotfiles-clipvault-native-history-20261203`. Worktree clean. All nine
source SHA256 values match `clipboard-history-source-validation.json`.
No implementation edit, runtime test, build, client connection, real
clipboard/history access or GitHub operation was performed by this lane.
This report is the only file written.

**No remaining source blocker was found after the inherited-lock correction.**
The source implements the proposed capture/delivery contract with native
Clipvault, SQLite replication and systemd supervision. This is source
readiness, not deployment or finished durable-picker UX. The parent still owns
qualification of the exact source combined with the other prepared changes.

## The concrete defect found and corrected

Initially only the Python parent held `capture.lock`. `subprocess.run()`
normally closes unrelated fds in its child. If that parent died after spawning
Clipvault, the surviving writer could commit after the sync worker claimed
pending work, copied an older snapshot and cleared claimed state. The final
commit might then have no pending delivery marker.

The final source passes the same flock fd into the actual Clipvault writer,
so the lock lifetime includes its input read and commit even if the Python
parent dies. It also passes the separate replication-lock fd into native
`sqlite3_rsync`, preserving manual-worker serialization if its parent dies.
This is a small lifetime correction, not another scheduler or transport.

The author's final VM receipt includes an actual native Clipvault process
paused on FIFO input, its Python parent killed, the inherited fd observed,
the lock still unavailable to another process, and eventual origin/replica
equality after the native writer finishes. This directly exercises the defect.

## Reviewed contracts

| Contract | Final source result |
| --- | --- |
| Mark before commit | Pending is created and fsynced under the same short lock the worker uses to claim it. The actual store child retains that lock. |
| Copies during delivery | Claim is an atomic rename; a later copy creates fresh pending state. Success removes claimed only. Full unpruned snapshots subsume older failed claims safely. |
| Failure/crash | Failed delivery retains state and returns failure for native restart/backoff. A repeated successful snapshot after a crash is harmless. Claimed-only state is checked at user-manager startup. |
| No network on capture lock | Replication releases the capture lock before starting SSH/SQLite. Manual sync uses a separate lock; capture does not wait for that network lock. Local Clipvault input/metadata work still takes its ordinary local processing time. |
| Missing origin | A missing database never creates an empty source or starts replication. Pending/claimed with a missing origin is a visible failure; the last NAS replica is preserved. First native ignored input can remove only its newly created marker when no database or older pending work exists. |
| Native supervision | Actual generated path/service units use `Restart=on-failure`, native backoff and path-condition rechecks. Sync also runs at user-manager startup without another copy or marker. A lingered manager need not restart on every login; documentation now uses the precise startup boundary. |
| Session lifetime | Capture is part of/requires/comes after `graphical-session.target`. Exact Domicile `a7bd6e7` source sets the manager's Wayland environment before starting its native session target. The target starts/stops the graphical lifetime; no new environment watcher is needed. |
| Retention and size | Capture explicitly disables count/age eviction and accepts up to 32 MiB. Direct native CLI defaults receive the same environment policy. Released upstream minimum length is zero; the VM includes a one-byte accepted payload. |
| Empty/sensitive state | `nil`, `clear` and explicitly supplied `sensitive` state are ignored rather than interpreted as history deletion. Native empty/whitespace/oversize omissions remain. Sensitive exclusion depends on that metadata being supplied; it is not automatic secret recognition. |
| SQLite ownership | Released Clipvault 1.3.0 links against the pinned patched SQLite. Both replication endpoints deliberately select existing unstable SQLite 3.53.3; NAS's older stable utility is not the receiver. NAS has a replica directory and executable, no clipboard daemon or second origin. |
| Persistence/permissions | The whole client directory includes DB/WAL/SHM/markers on persistent ext4 home. NAS target is in persistent home. Client directory is 0700 and origin DB 0600; NAS replica directory 0700 is its confidentiality boundary. NAS DB file mode is not independently claimed 0600. |
| Active clipboard | The integration reads local offers and replicates a database. It never writes either machine's active selection. Restoring an old item is an explicit native client action. |

The exact Domicile source inspected for session ordering is
`/nix/store/zsrvv7qvp3ph9hwx03530dqwnwgf4mjv-source/platform/core/launch/src/graphical_session.rs`
and its `distro/share/domicile-session.target`. The earlier stale citation to
`6f4cabd` was corrected in the final documentation to the actual selected pin.

## Qualification evidence and its limits

The owning agent's final disposable Strix VM run passed **11 cases in 45.33 s**,
with 23 equal replica entries and 12 transfer attempts. It covers generated
watcher environment/stop/start lifetime, first ignored whitespace, offline retry
without another copy, 16 concurrent captures during paused delivery, a copy
after the snapshot but before worker exit, actual writer-parent death,
claimed-only reboot, missing-origin preservation, markerless catch-up, explicit
sensitive/clear state and private files/no failed-unit spin. I reviewed this
receipt and the corresponding test source; I did not rerun the VM.

The watcher lifecycle case substitutes an environment-recording process for
`wl-paste`; it establishes unit/environment/lifetime wiring, not a physical
Wayland copy. Actual wl-paste/Clipvault/Domicile coexistence was tested
separately in the earlier private inner-Wayland proof. Generated production
backoff is 30 seconds; the VM deliberately shortens that to two seconds.
Private loopback SSH is not a WAN/radio performance test. Retained fixture
failures are listed in the author's receipt rather than counted as passes.

## Deliberate remaining seams

- **Physical seat acceptance, including catch-up load, is unmeasured.** A
  dedicated SQLite SSH connection avoids sharing hc's framed machine line,
  but still competes for the same WLAN/radio and bandwidth. No claim is made
  that it removes all network contention or preserves exact typing latency
  during a large backlog. Do not add QoS/traffic wrappers without measurements.
- **Domicile's current picker remains memory-backed.** Durable local rows can
  be listed/restored through native Clipvault offline; this source does not
  populate the existing picker after reboot or add a new shortcut. Physical
  Chrome, built-in browser, native Nvim and multiple MIME representations remain
  later seat checks, together with the existing ordinary clipboard behavior.
- **Native CLI mutation is not a new capture event.** Direct `clipvault delete`
  or `clear` bypasses pending marking. It reaches NAS on a subsequent capture,
  user-manager startup or an idle/manual catch-up. Native systemd coalesces
  `start` requests while a job is already active; this is not a per-request
  delivery acknowledgement. No immediate-mutation sync claim is made.
- **Retention is a full replica policy.** Laptop disk use grows; explicit
  deletion propagates. This is not a bounded laptop cache plus an immutable
  NAS archive. Identical payloads deduplicate, omissions remain native, and
  32 MiB is an acceptance cap rather than a peak-memory bound. The measured
  large-image metadata decode cost remains documented.
- **Adopt NAS support first, then the client through the ordinary update.**
  Neither branch source nor passing VM results activate anything. No live
  compositor, hc core, terminal or user manager needs a restart for these tests.

Primary implementation paths: `home/clipboard-history.nix`,
`pkgs/clipboard-history/clipboard-history.py`,
`pkgs/clipboard-history/replication-ssh.sh`, `pkgs/clipvault.nix`,
`tests/clipboard-history/vm.nix`, and `docs/clipboard-history.md`.
The final source/receipt manifest is
`/tmp/dotfiles-next-pass-20261203/clipboard-history-source-validation.json`.
The earlier architecture review remains `sync-contract-review.md` beside it;
its “proposed integration” status is superseded by this specific qualified
source, while its power-loss/physical-seat wording limits remain.
