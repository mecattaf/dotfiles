# Local Wayland history and a one-way NAS replica

This source adds a persistent history backend and native database replication.
It does **not** make Domicile's existing in-memory picker show durable rows after
reboot. That picker integration remains the separate desktop pass. No live
clipboard is synchronized and NAS runs no clipboard daemon.

The client captures through upstream `wl-paste --watch` and Clipvault 1.3.0.
Clipvault is built from its released source against the SQLite of the client's
package set (the unstable `nixpkgs` input), not the older SQLite bundled in its
upstream release binary; `pkgs/clipvault.nix` asserts at least 3.51.3, the
WAL-reset fix. The NAS's stable nixpkgs carries an older SQLite, so this module
deliberately installs the unstable input's `sqlite-rsync` on **both** endpoints.
The exact version is whatever that input pins, so this text does not name it.
Evaluated on 2026-12-08: the client's `sqlite` and `sqlite-rsync` are both 3.53.3,
the NAS's own `sqlite` is 3.51.2, and the `sqlite-rsync` in the NAS home profile
is 3.53.3. Re-check with
`nix eval --raw .#nixosConfigurations.<host>.pkgs.sqlite.version`.

Update NAS first: it needs that executable in Tom's profile and the private
replica directory. Then adopt the client source in a normal update. This is
source preparation, not permission to activate either device or restart a live
compositor, core or user manager.

## Storage and delivery

The only origin is `~/.local/share/clipvault/history.db` on the client. Keep its
**whole directory**, including WAL, SHM and pending/claimed state. Client home
is persistent ext4; NAS home is the persistent NVMe pool. The replica is
`nas:/home/tom/.local/share/clipvault/replicas/client/history.db` in a directory
owned by Tom with mode 0700. The origin database is 0600. The NAS directory's
0700 protection is the confidentiality boundary even if the native receiver
creates its database with a different file mode.

Automatic count/age eviction is disabled (`--max-entries 0 --max-entry-age 0s`).
The laptop retains its full accepted history offline, then native
`sqlite3_rsync` copies a consistent snapshot while capture continues. NAS may
read the replica but must not write it. Local disk growth is the tradeoff:
this is a replica, not a bounded laptop cache plus a separate forever archive.

A short local flock protects marking pending **before** the store and claiming
that marker. Its fd is inherited by the actual Clipvault writer, so killing
its Python parent cannot let sync snapshot before a surviving child commits.
The network never runs under this capture lock. The worker takes a separate
replication lock, inherited by the native transfer subprocess, to serialize
manual invocations too.

The native systemd path rechecks pending state after each job. Copies during
a transfer create a fresh pending marker; success removes only the claimed
marker. Failures leave state and use native `Restart=on-failure` with 30-second
backoff, without requiring another copy. User-manager startup/boot starts an unconditional
catch-up for an existing origin, even without a marker. A missing origin never
creates an empty database or overwrites the last NAS replica. A previous marker
with a missing origin is a visible failure until the origin is recovered.

`clipboard-history-watch.service` follows `graphical-session.target`. Pinned
Domicile sets its Wayland environment on the user manager before starting that
native target. The watcher stops when the graphical session ends. Sync follows
the ordinary user manager and needs no compositor. There is no timer, recurring
full-history refresh, conflict resolver or custom database protocol.

## Native history commands

A fresh login exports `CLIPVAULT_DB` for direct native CLI use. These explicit
paths also work from an older shell whose environment has not refreshed:

```sh
clipvault --database "$HOME/.local/share/clipvault/history.db" list
clipvault --database "$HOME/.local/share/clipvault/history.db" get --index 0 | wl-copy
```

The second command explicitly restores the newest local entry to the current
Wayland clipboard. Normal copy/paste and Domicile's current native history
continue independently. Listing and restoring remain local and work offline.
There is no new desktop picker or keybinding in this change.

To request catch-up or inspect delivery, use native systemd:

```sh
systemctl --user start clipboard-history-sync.service
systemctl --user status clipboard-history-sync.path clipboard-history-sync.service
journalctl --user -u clipboard-history-watch -u clipboard-history-sync
```

To pause delivery deliberately, stop **both** its path and service; restart the
path and service together to resume:

```sh
systemctl --user stop clipboard-history-sync.path clipboard-history-sync.service
systemctl --user start clipboard-history-sync.path clipboard-history-sync.service
```

Direct native `clipvault delete` or `clipvault clear` bypasses the capture
handoff's pending marker. Their changes reach NAS on the next capture, user-manager startup
or explicit sync, not immediately on every arbitrary CLI mutation. Explicit
deletion then propagates to the replica. Clearing only the current selection
is not an instruction to erase history; capture ignores that state.

## Policy and remaining checks

The accepted item cap is 32 MiB, configurable with
`services.clipboardHistory.maxEntryBytes`; it is not a peak-memory bound.
Upstream can return success when omitting an oversized item. Empty/whitespace entries and those explicitly marked
`CLIPBOARD_STATE=sensitive` are omitted; that requires the producer to supply
the sensitive metadata. Identical content deduplicates. No pins or total-byte quota are added. Browser offers containing
several MIME representations use upstream wl-paste's native selection; raw
browser image/HTML selection and the physical Chrome/Nvim workflow still need
the later seat acceptance check. No second watcher or new MIME-selection policy
is silently introduced here.

A roughly 25 MB 4K PNG in the earlier linked-source measurement needed about
148 MiB transient memory because upstream decodes images for metadata. Plain
text storage was about 5 ms/11 MiB for Clipvault itself; this does not measure
the new handoff or the Intel laptop. The watcher is reactive, not a constantly
refreshing desktop panel.

The dedicated [VM test](../tests/clipboard-history/vm.nix) runs the actual
generated sync/path units, real released Clipvault, native SQLite replication
and private loopback SSH. The watcher lifecycle fixture substitutes only its
Wayland executable with an environment recorder; actual wl-paste/Clipvault
coexistence was proven separately in a private inner-Domicile session. Neither
fixture substitutes for physical seat acceptance or picker integration.

On Strix, build that driver from the checkout, then run it through:

```sh
runtime-test --allow-kvm -- /nix/store/...-nixos-test-driver-clipboard-native-history/bin/nixos-test-driver
```

The derivation expression is:

```nix
let f = builtins.getFlake "path:/absolute/staged/dotfiles";
in (import /absolute/staged/dotfiles/tests/clipboard-history/vm.nix {
  pkgs = f.nixosConfigurations.client.pkgs;
  home = f.nixosConfigurations.client.config.home-manager.users.tom;
}).driver
```

Check compute's `/nix` free space before building. Do not start a second user
manager in the live runtime: an unprivileged private manager was refused cgroup
creation, so the lifecycle proof uses its own disposable VM.

Primary references: [Clipvault 1.3.0](https://github.com/Rolv-Apneseth/clipvault/tree/v1.3.0),
[SQLite's native replication](https://www.sqlite.org/rsync.html),
[SQLite WAL reset fix](https://www.sqlite.org/wal.html#walreset),
[systemd.path](https://www.freedesktop.org/software/systemd/man/latest/systemd.path.html),
[pinned Domicile environment ordering](https://github.com/cprussin/domicile/blob/a7bd6e7092fd1a7ad32a59d31f80a4881042e234/platform/core/launch/src/graphical_session.rs).
