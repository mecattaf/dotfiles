# Update readiness and open seams — independent review

3 December 2026, approximately14:23UTC. Read-only review of the reports,
receipts, current source status and prior combined-build record. No test,
client connection, live clipboard/service operation, source edit, activation
or GitHub write was performed by this lane. This report is the only file
written. The review does not introduce another approval process.

## The useful conclusion

The native fish / Atuin / Huion and native hc changes have concrete source and
build qualification. Native Nvim has real persistence, clipboard and recovery
proofs, but its latest separate-window/hold edits were still uncommitted when
this review inspected `/tmp/native-nvim-integration`. Clipvault is a good
component-level selection; its fleet capture, pending delivery and history UI
are still proposed integrations. An ordinary dotfiles update does not install
those unimplemented parts by implication.

The previous combined source at `429af797` is evidence, **not today's final
update source**. It combines older PR heads and still has the old editor overlay.
It also predates the parallel agency work in the canonical checkout. Reconcile
the intended changes onto the current agreed source, then build that exact
result on Strix. Do not activate the old qualification snapshot over unrelated
current work merely because it built successfully.

## What is actually qualified

| Area | Evidence established | Remaining boundary |
| --- | --- | --- |
| Native fish / Starship removal | Exact prompt/status/path checks on Fish4.7.1 and4.8.1; PR829 implementation at42dc12f7; full client build and selected checks | New shells adopt the prompt. Already-running shells may retain old functions; don't forcibly reinitialize live sessions. |
| Atuin retirement | Active client/server/port/key-delivery declarations removed; old data retained | Declaration adoption, not a claim that the existing NAS process has already stopped. |
| Huion | Default source gate removes capture/upload/udev/BlueZ integration; client units blocked for the current boot | Runtime condition expires at reboot; durable off state requires normal adoption. No Bluetooth restart occurred. |
| Native hc transport | Real private machine/SSH lifecycle and byte timing; same viewer/PTY/program survives reset/blackhole; remote progress continues | Actual Zenbook Wi-Fi/Intel desktop remains unqualified. Production silence/retry timing differs from accelerated fixture. |
| Native Nvim persistence/reconnect | Dirty named and unnamed buffers retained on NAS; native `:connect` recovery already exists; current upstream runner/client code matches tested pin | Automatic retry by an exited TUI was not observed. Use native recovery, not an exit-code loop. |
| Kitty hold | Actual0.50 run-shell backend retained same PTY and local fish, followed by native reconnect to same NAS editor | New OS-window launcher source and managed desktop interaction need their own final check. Do not globally add hold to hc windows just to solve Nvim lifetime. |
| Nvim clipboard | Actual native TUI emitted correct OSC52 writes for yank/delete; client bracketed paste and synthetic reads passed | Current Zenbook session has not been repaired/deployed. Physical Kitty→Domicile/history acceptance remains a seat check. |
| Clipvault package/storage | Released1.3.0 source linked to SQLite3.53.3; upstream tests plus byte/concurrency/retention/native replication proofs passed | Tested Nix recipe is a proof package, not an installed fleet module/service. Use this source build, not the older bundled-SQLite binary unchanged. |
| Domicile coexistence | Real private inner-Wayland Domicile text/image copy, native history restore and Clipvault capture passed; replica did not change selection | Not physical Chrome/built-in browser/native Nvim qualification. Native history UI still has separate current-row/source-lifetime caveats. |
| Existing combined build | `429af797`: complete client closure, hc-station/nas-agent-host/fleet-roles builds, complete flake evaluation | Does not qualify later code edits, every check build, the actual merged fleet source or end-to-end desktop UX. |

## Open seams before claiming clipboard history is finished

1. **Declare the actual package and local capture service.** Pin the tested
   released Clipvault source and current SQLite, configure `wl-paste --watch`
   for the correct Domicile Wayland session, and select an explicit persistent
   application directory. Retain the database directory including WAL/SHM,
   not only the main `.db` file.
2. **Implement and qualify the small pending-delivery handoff.** The proposed
   marker/claim protocol plus native systemd restart/backoff is reasonable,
   but no shipped worker/units or offline-reconnect supervisor proof exists.
   Required cases are offline copies followed by reconnect with no new copy,
   a new copy during transfer, interrupted delivery, worker death, claimed-only
   reboot state, successful retry and start-limit/stop behavior. Keep the
   network outside the short local capture/claim lock.
3. **Keep the origin unpruned for the stated guarantee.** Verified flags
   `--max-entries 0 --max-entry-age 0s` preserve all accepted unique payloads,
   avoiding a per-entry acknowledgement/outbox implementation. This uses
   laptop disk and mirrors explicit deletions. A bounded laptop plus permanent
   NAS-only archive is a different design; don't quietly substitute it.
4. **Keep payload policy explicit.** The tested32MiB cap matches the existing
   image expectation. Clipvault can return success when an oversized input is
   omitted, and identical payloads deduplicate. Say “accepted captured
   payloads,” not a literal record of every copy event. Actual rapid Wayland
   capture, rich MIME and sensitive-marker behavior still need qualification.
5. **Connect durable history to the Domicile picker.** Passive storage does
   not automatically populate the current memory-only native history after a
   reboot. The user can keep ordinary clipboard behavior while this is built;
   do not advertise full durable-history UX merely because the database works.
6. **Keep NAS a replica, not another clipboard writer.** Native SQLite permits
   NAS reads during replication. Do not initialize a missing origin just to
   make a sync attempt succeed, and do not write either active clipboard during
   replication. One-way full-history replication needs no conflict resolver.

## Open seams for terminal/editor integration

- Finish and qualify the small PR818 delta: separate Kitty OS window, native
  hold, explicit local cwd, and distinct SSH-connectivity/version errors. The
  built-in reconnect picker and retained NAS server remain the mechanism.
  Both accidental tunnel loss and intentional quit return0; a generic restart
  loop would violate intent.
- Check new-window identity: it should not inherit the hc terminal marker into
  a native editor/local-fish fallback, or retain an hc-only image binding by
  accident. `--type=os-window` without environment copying appears appropriate;
  inspect/qualify it rather than infer identity from the parent title. Stable
  desktop pairing and warm switching remain the user's separate Domicile pass.
- Native `terminal.put` is now a credible replacement for remote Python image
  staging **on an independent native API connection**, not an unconditional
  move onto the interactive machine line. Preserve window/station identity,
  no-Enter paste behavior and an explicit choice for >8MiB files and file
  lifetime. The independent proof used synthetic bytes, not real PNG/harness
  attachment import.
- `speak-clipboard` native exec/file-write is a next small candidate. Preserve
  NAS-owned storage lookup, speech-queue ownership and article-size limits.
  Large inline writes need the same shared-line contention consideration.
- Remote file hyperlinks, NAS-versus-client cwd, links inside local Nvim
  scrollback and private HTML preview routing remain explicit integration work.
  Fresh command markers pass through hc; repaint does not restore all historic
  command boundaries. Do not promise every scrollback mode behaves identically.
- The exact cause of the reported post-update typing regression is still not
  established by these improvements. SSH's20ms cadence was unchanged; earlier
  LAN/Tailnet stalls support a wireless-path contribution. Measure the actual
  new client path after supervised adoption, rather than relabel an optimization
  as proof of the regression's trigger.

## Minimum adoption order for the intended update

1. Choose the exact current source that incorporates the intended feature
   changes and preserves parallel agency work. If including native Nvim,
   include its latest qualified editor delta; otherwise leave that feature
   out until ready. Retain the newer native hc transport/tests when
   reconciling the old overlapping editor PR. Record its commit/tree.
2. Build/evaluate that exact merged source on Strix through the existing fleet
   workflow. The previous client build is a baseline; it is not evidence that
   a later NAS or client generation is already built. Before each build check
   `/nix` free space; never fall back to local NAS compilation.
3. Adopt the **NAS helper/package side first**: the qualified `hc-station
   connect` entrypoint must exist before a client launcher calls it. Native
   Nvim must already be the declared compatible version on NAS before the new
   client UI preflight. Use the existing raw-file ordering and live-core
   safeguards; this is not authorization to restart active hc or harnesses.
4. Adopt the client source/closure through the normal attended/idle-target
   update procedure. Keep existing NAS stations; reconnect by their stable
   identities. Do not create another Claude/Codex instance to replace a frozen
   client view. The selected candidate's hc silence threshold is25seconds and
   native backoff can reach30seconds, so reconnection is not guaranteed instant.
5. Perform the small physical-seat check once authorised: native hc attachment
   recovers the same station; native Nvim visible dirty buffers reconnect;
   yank/delete reaches the client history; local Kitty scrollback remains
   local; closing/detaching has the selected intentional behavior. This is a
   validation boundary, not a demand to disturb the current working client.
6. Include Clipvault only when the capture/delivery declarations and their
   lifecycle tests exist. Otherwise explicitly leave it out of this update,
   while keeping the tested backend choice and the current Domicile clipboard.

## Broader audit findings to keep separate

The new confirmed Tailscale pre-wait and Navidrome false-success findings are
useful small follow-ups, but are not changes already included by these reports.
The journal archive/credential ownership gap belongs to deferred NAS issue828.
Battery-unit redundancy needs a client hardware check; private-CA hostname
alignment needs a decision about retained CA usage. Preserve `rollback-offline`:
native extra lookups still do not provide its zero-evaluation/network promise.
The BlueZ snapshot and music preflight ideas remain scoped candidates.

Coverage is broad but bounded. The CLI lane inventories38 top-level executables
plus selected packaging/Fish functions; the declaration lane inventories128
files. Neither claims every implementation line is proven. Agency internals,
Domicile switching/layout, deeper NAS configuration and the concurrently edited
untracked programs remain outside this review. A further data/print/font lane
was still running when this readiness report was prepared.

## GitHub identity correction

Wrong-account issue827 has been **deleted** (HTTP410), not merely closed.
Correct issue828 and PRs818/826/829 are authored by `mecattaf`. Root's shared
runtime rule now requires verifying `gh api user --jq .login` before each
authorised write and using `gh`, never the `rawa-care` linked connector write
tools. The rule is the intentional tracked modification in the canonical raw
checkout; the four user untracked bin programs remain untouched. No broad
account or credential switch is needed.

## Review sources

- `clipboard-selection.md` and `sync-contract-review.md`
- `same-window-recovery.md` and `independent-native-put.md`
- `hc-native-usage.md`
- `domicile-clipboard-coexistence.md`
- `remaining-cli-audit.md` and `remaining-nix-services-audit.md`
- Prior `/tmp/dotfiles-followup-20261203/combined-native-qualification.md`
- Read-only canonical/worktree state observed at approximately14:20UTC

All report paths above are under `/tmp/dotfiles-next-pass-20261203` unless an
absolute path is given. Source status can advance after this snapshot; update
the readiness statement when the owning agent commits/tests the pending delta.
