# Independent review: one-origin clipboard-history replication

3 December 2026. Read-only review of the proposed contract, released-tool
source references, synthetic receipts and native systemd/SQLite documentation.
No tests, client contact, real clipboard access, implementation changes or
GitHub writes were performed by this review lane.

## Conclusion

The proposed **unpruned local Clipvault history plus native SQLite replica**
fits the stated one-origin/offline requirement. It does not need a per-entry
delivery ledger, conflict resolver, second clipboard daemon on NAS, or custom
database transport. All of the capture/pending/retry wiring is still proposed,
so this is an architecture review rather than completed delivery qualification.

The checked receipts support the components: the linked SQLite3.53.3 build
preserves bytes, accepts the configured32MiB payload, permits concurrent stores
during native replication, and retains/replicates1006 entries with automatic
count/age eviction disabled. The Domicile coexistence receipt separately shows
that ordinary copying, public native-history restoration and selection state
continue independently of database replication.

## Conditions needed for the simple design

1. Keep `--max-entries 0 --max-entry-age 0s`. A rolling origin can evict an
   offline item before any replica sees it. Full local history avoids this
   problem at the cost of local disk growth.
2. Persist the **directory containing the database**, including any WAL/SHM
   companions, plus pending/claimed state. Persisting only the `.db` file is
   insufficient if its newest committed rows still reside in WAL at shutdown.
   An explicit path such as `~/.local/share/clipvault/history.db` permits
   retaining that small application directory rather than all of `.local/share`.
3. Keep NAS a replica: read queries are allowed during native replication;
   another NAS history writer would violate this ownership model. A fresh read
   transaction sees the newer generation after completion.
4. Do not initialize an empty origin simply to make a sync attempt succeed.
   A missing origin should leave NAS untouched. An explicit local clear/delete
   propagates in this mirror model; it is not an immutable NAS archive or an
   automatic client-reset recovery protocol.

## Pending-state protocol

Marking pending **before** the local store under the same short lock used to
claim pending work is sound. Hold that lock through local store completion,
then release it before network I/O. This closes the commit-before-marker crash
gap without putting the network on the copy path.

Claiming work by atomic rename also avoids the classic race in “copy, compare
mtime, unlink dirty”: a later copy must create fresh pending state that the
older transfer cannot clear. A successful worker removes only the state it
claimed. A failed/interrupted worker retains it. Replaying a completed copy
after a crash is harmless with native full replication.

An unconditional startup catch-up remains valuable even when no marker is
present. It covers watcher/marker loss and makes boot behavior independent of
inotify receiving a new event. Failed delivery must retry without another
clipboard copy. The initial caller should neither remove state on failure nor
pretend a failed transfer succeeded.

## Native systemd backoff: use it, then qualify the unit wiring

The generic systemd.path documentation warns that existing path conditions are
rechecked on service completion and can cause a restart loop/start-limit
failure. That warning does **not** prove `RestartSec` is bypassed when the
service is configured for native restart.

The pinned systemd261 source gives a more precise picture: a running path
trigger removes its inotify watches; while its target service is active or
activating, it stays in that running/unwatched state. Automatic restart is an
activating service state, and path notification handling is deferred. This
supports native coalescing during an in-flight transfer and restart delay,
including a new dirty marker created during failure/backoff. Do not invent a
custom scheduler based on the broader man-page wording alone.

The final generated path/service units still need a private user-manager proof:
offline failure with a new copy during transfer, bounded retry, success with a
late copy near worker exit, claimed-only reboot/startup, and start-limit/stop
behavior. Watching only fresh dirty state plus explicit startup handling of
claimed state is one small option; watching both markers may also work with
the correct native restart wiring. Neither arrangement was executed here.
Avoid calling the proposed units “fully qualified” before that test.

Primary sources: [systemd.path](https://www.freedesktop.org/software/systemd/man/latest/systemd.path.html),
[pinned path.c](https://github.com/systemd/systemd/blob/v261/src/core/path.c#L476),
[pinned service.c](https://github.com/systemd/systemd/blob/v261/src/core/service.c#L2170),
[SQLite replication](https://www.sqlite.org/rsync.html).

## Wording limits

“All successfully captured, accepted payloads reach NAS after a successful
catch-up” is accurate for this design. It is not a literal record of every
copy event: identical payloads deduplicate, configured exclusions still apply,
and the released tool returns success when an oversized input is omitted.
Exit0 alone therefore cannot certify that an arbitrary copy was stored. Surface
actual store errors, retain the explicit size policy, and do not claim physical
power-loss or complete desktop-picker integration from the current CLI tests.

The sidecar stores and the replication tool copies databases. Neither needs
to write the active Wayland selection. Domicile's existing source-lifetime and
picker-current-state caveats are separate; history storage alone does not
silently fix them.
