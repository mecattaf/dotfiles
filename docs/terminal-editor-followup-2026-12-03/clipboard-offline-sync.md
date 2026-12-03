# Clipboard history: offline Zenbook capture and a durable NAS replica

Research and isolated synthetic proofs, 2026-12-03. No Zenbook contact, real clipboard/history reads, clipboard injection, compositor restart, fleet activation, new network listener or service installation. Tests ran on Strix through its `runtime-test` wrapper. Atuin is retired; it has no role in this proposal.

## The recommendation

Keep capture, current selection and a durable recent-history store on the Zenbook. Replicate completed, consistent history snapshots to the NAS asynchronously. NAS unavailability must never enter the copy/paste path. Start with **cliphist as the local storage component and standard one-way file transfer**, rather than writing a clipboard synchronization engine or adopting clipdir before its correctness gaps are fixed. The remaining small integration is snapshot publication and delivery supervision; it is not already provided by cliphist. Native Domicile history integration must be designed before deployment.

The latest instruction adds NAS replication to the October requirement for a fully functional offline client. Because the Zenbook is the **only capture origin**, we do not need peer-to-peer clipboard merging or automatic changes to a second device's active selection. The least-glue first version is a **NAS replica of the same bounded recent history**. This provides persistence/backup; it does **not** promise to retain every copy or a larger NAS archive.

```text
Zenbook applications / Kitty / native remote-Nvim UI
                    ↓ local Wayland clipboard
            durable local recent history
                    ↓ consistent local snapshot; release DB lock
       asynchronous one-way transfer, retried after reconnect
                    ↓
            NAS replica / retained backup
```

There is a real fork in scope: **a replica** follows the bounded local history; **an archive** can retain entries after local eviction. The latter needs separate rules for explicit deletion, automatic expiry and pins. Keeping every old snapshot without limits would create an accidental archive and unbounded disk usage.

For example, with a 750-entry local limit, 1,000 different copies while disconnected leave at most the newest 750 to replicate. The other 250 may never have reached the NAS. Snapshots cannot recover them. Retaining occasional older snapshots also cannot recover copies created and evicted between snapshots. A promise to retain **every accepted copy until acknowledged by NAS** requires an unsent watermark/spool protected from local eviction, or an established file-native store with those semantics. That is additional scope, rather than a setting already provided by cliphist. The current user request does not explicitly demand forever retention, so this pass recommends the bounded replica as v1 and clearly leaves the complete-archive contract open.

| Contract | Least-glue bounded replica | Complete NAS archive |
|---|---|---|
| Local copy/paste and recent history while offline | Yes | Must still be local |
| Local history survives normal reboot | Yes, from local disk, without NAS | Must still be local |
| NAS retains an acknowledged copy of current rolling history | Yes | Yes |
| Every accepted offline copy survives local item/age eviction before reconnect | No | Needs acknowledgement-aware retention/spool |
| NAS keeps older entries beyond the local working set | Only if separately retained snapshots happen to contain them | Deliberate archive policy |
| NAS retained history is fully available while laptop is offline | No automatic promise | Requires downloading/storing that history locally |

NAS history **browsing/recovery** is a third concern, separate from active clipboard sharing. A future native panel can show the local store immediately, and offer an explicit NAS-history search/recovery operation when connected. A retained replica can be queried read-only with cliphist; selection should identify both the snapshot generation and entry ID before fetching full bytes. The local clipboard changes only after the user selects an entry. Reboot recovery should normally use the local persistent store, so the picker does not need to contact NAS at login. Recovery from a NAS backup after local data loss must restore a stopped/single-writer local database. No NAS GUI compositor or clipboard owner is needed for either operation.

## What exists today, and what does not

Domicile's inspected revision `a7bd6e7092fd` keeps 32 copies, up to 128 MiB, in memory. Individual limits are 1 MiB text and 32 MiB images. Its SDK exposes IDs, previews, thumbnails, select and remove; it does not expose a full-payload import/export or external history-provider API. Saving those previews would truncate the history. An external manager can capture through the supported `ext-data-control-v1` / `zwlr_data_control_v1` protocols, but adding it does **not** make its disk entries appear in Manganese's native history panel. [Domicile policy source](https://github.com/cprussin/domicile/blob/a7bd6e7092fd/platform/core/host/src/clipboard.rs), [clipboard SDK](https://github.com/cprussin/domicile/blob/a7bd6e7092fd/platform/sdk/core/src/desktop/clipboard.ts), [clipboard documentation](https://www.domicile-desktop.com/docs/manganese/clipboard).

The old arrangement really did provide durable local history: Sway/Hyprland used separate text/image `wl-paste --watch cliphist store` handlers. Later Vicinae provided disk history, one-day expiry for ordinary entries and retained tagged entries. November's Domicile migration removed that backend in favor of the native memory list. The [lineage report](/tmp/dotfiles-efficiency-audit-20261203/clipboard-lineage.md) records the source commits and primary journal links. The latest user instruction supersedes that report's earlier client-only ruling by adding a NAS replica; it preserves the offline requirement.

### Cliphist: released versus unreleased capabilities

Latest published release remains **v0.7.0, October 11, 2025**. Master inspected on December 3 is `9dc71f4182400b38b92e5e6c877010a01bd70020`, December 1, 2026. A Nix implementation must pin the intended version explicitly. [Release](https://github.com/sentriz/cliphist/releases/tag/v0.7.0), [released source](https://github.com/sentriz/cliphist/blob/v0.7.0/cliphist.go), [current master source](https://github.com/sentriz/cliphist/blob/9dc71f4182400b38b92e5e6c877010a01bd70020/cliphist.go).

| Capability | v0.7.0 | Inspected master |
|---|---|---|
| Byte-preserving accepted text/image payloads | Yes | Yes |
| Local durable database | bbolt | bbolt, plus metadata |
| Default item / recent-dedupe limits | 750 / 100 | Same defaults |
| Individual payload limit | Hardcoded 5,000,000 bytes; larger inputs silently skipped | Configurable `max-store-size`, default 5 MB |
| Bounds input allocation before reading | No: reads all stdin before checking size | Still reads all stdin before checking size |
| MIME / timestamp listing | Not available | Added |
| Age-based expiry / standalone compact command | Not available | Added |
| Pins, total disk-byte quota | No native mechanism found | No native mechanism found |
| Network sync / supported history export-import command | None | None |

Both versions ignore whitespace-only inputs. Byte-preserving means accepted payloads round-trip exactly; it does not mean every possible selection is stored. The release's image cap is materially below Domicile's 32 MiB limit, so an image can appear in the native memory history yet be absent from persistent cliphist history. Raising the master cap would require a deliberate count/bytes policy rather than copying the default 750-item limit blindly.

**Do not describe unchanged v0.7.0 as satisfying perfect text-and-image history.** An 8 MiB screenshot can be silently absent. A text-focused interim store would be an explicitly narrower contract. The full requested image contract needs a version/configuration that accepts the agreed image sizes and a bounded read that rejects oversize entries rather than truncating them. Piping only the first N bytes into a normal store would corrupt the retained payload; it is not an acceptable memory-limit workaround.

Master's MIME capture also depends on **wl-clipboard PR #297**, merged August 6, 2026, after its latest release v2.3.0. That change supplies `CLIPBOARD_TYPE` to watch handlers. Current released wl-clipboard does not supply that new field. Separate text/image watchers can store two representations as separate entries; that is not identical to Domicile's single entry containing text plus an image. [wl-clipboard release](https://github.com/bugaevc/wl-clipboard/releases/tag/v2.3.0), [PR #297](https://github.com/bugaevc/wl-clipboard/pull/297).

The default database lives under `$XDG_CACHE_HOME/cliphist/db`. For a retention contract, configure an explicitly persistent local data/state location and private permissions. A cache location is a poor promise of durable personal history. Count and per-item limits bound live logical contents, not exact bbolt file size; deleted pages are reusable and compaction is a separate operation.

## Why not synchronize the open database file?

The database has one local writer owner. Never place it on SSHFS or make both machines open one shared writable file. Do not send arbitrary live-file copies and call them consistent backups. bbolt offers `Tx.CopyFile` / `Tx.WriteTo` and a `bbolt compact -o destination source` CLI for consistent copies. A copy made within the same process's read transaction can coexist with its writer; an **external** backup process takes a shared file lock, which blocks cliphist's separate writer process. Cliphist's writer lock timeout is one second. [bbolt backup/locking documentation](https://github.com/etcd-io/bbolt/blob/v1.3.9/README.md), [Linux locking implementation](https://github.com/etcd-io/bbolt/blob/v1.3.9/bolt_unix.go), [compact CLI](https://github.com/etcd-io/bbolt/blob/v1.4.3/cmd/bbolt/main.go).

The required ordering is: publish a complete snapshot locally, release its DB lock, **then** attempt network transfer. A disappearing network must never leave the local database locked. Publish through a temporary file and atomic rename, with the receiver querying a completed replica. A reader already using the previous immutable replica can finish before the next snapshot replaces it.

Compaction can replace the source inode. A future wrapper must copy the descriptor it actually locked, or coordinate snapshot/compact/wipe through one common outer lock. Merely locking one pathname and subsequently copying whatever that pathname now names is insufficient. Large-history snapshot time, queueing and compaction overlap remain deployment proofs; the small synthetic result below does not settle them.

## Delivery and resource behavior

`wl-paste --watch` uses clipboard events. Short-lived store commands do the disk work; the complete history need not remain in a GUI process's memory. This is a genuine fit for a light client, but oversized inputs can still cause transient allocation. Domicile already holds its own bounded memory history, so running an external store also means a second capture/read path.

Use the existing system manager for bounded delivery retries and a standard transfer implementation. Pending state must survive reboot; a retry after reconnection must work **without another copy event**. NetworkManager provides a possible reconnect trigger in this fleet, but Wi-Fi connected is not proof NAS/Tailscale is reachable, and `network-online.target` is not a recurring reconnect notification. Bounded backoff while a transfer is pending is appropriate; repeatedly scanning/decrypting clipboard payloads while idle is unnecessary.

The current downloads-mirror is a useful precedent for rsync's resumable partials and atomic final replacement. Its documented event-only path retries on another file event or an external routine, so reusing it unchanged does not prove clipboard catch-up after reconnect. Do not silently add an agency dependency here. [Existing transfer design](/home/tom/mecattaf/dotfiles/docs/downloads-mirror.md).

If a dedicated maintained file-sync service is preferred, Syncthing supplies filesystem watching, reconnect handling, atomic destination files and send-only / receive-only folders. It would synchronize **published snapshots or immutable entry files**, never the live database. Its resident index and disk scan policy must be measured for this small folder before choosing it; no resource figure was measured in this pass. Its rescan interval can be disabled, but its own documentation describes external rescan triggering in that case, so reliability must still be proved. [Synchronization mechanics](https://docs.syncthing.net/users/syncing.html), [configuration](https://docs.syncthing.net/users/config.html).

Lsyncd is another existing inotify-to-rsync delivery loop; its `insist` mode retries failed startup synchronization. It avoids writing a new delivery loop, but its latest published release is 2.3.1 from November 2022 and it adds another resident component. Evaluate that maintenance/resource tradeoff explicitly if using it. [Official design](https://lsyncd.github.io/lsyncd/), [retry behavior](https://github.com/lsyncd/lsyncd/blob/master/docs/manual/invoking/index.md), [release](https://github.com/lsyncd/lsyncd/releases/tag/v2.3.1).

The archive must not depend on a live terminal. hc's `terminal.put` and chunked terminal uploads are terminal-owned ephemeral attachments, with an 8 MiB total limit and 1 MiB pieces, removed with the terminal record. That is the wrong ownership/lifetime for backups. **hc also has a general `file.write` API:** arbitrary base64 bytes, atomically replacing a requested path, up to 8 MiB raw in one inline call. It does not require the terminal attachment route. Thus it would be inaccurate to say hc cannot write persistent files or that SSH is required merely to authenticate between these machines. However, that API is not a binary bulk streaming/resume or history-replication service; `file.read` is text-only, and the event subscription is not a documented machine-connection event API. The synthetic 8 MiB database is already at the raw-write limit; larger histories exceed it. Control-frame latency effects have not been measured. A per-entry archive using `file.write` is technically possible within the cap, but would still require the queue/acknowledgement logic we are trying to avoid inventing. Prefer a standard independent file-transfer route for snapshots. Tailscale supplies reachability, rather than a history replication protocol. [Pinned API source](/tmp/hc-native-audit/src/crates/herdr-core/src/api.rs), [file operations](/tmp/hc-native-audit/src/crates/herdr-core/src/files.rs).

## Existing tools checked before proposing glue

| Tool | Useful part | Why it does not currently replace the proposed arrangement |
|---|---|---|
| **cliphist** | Established byte-preserving local history, event-driven capture, CLI retrieval | No network sync or snapshot/export command; native Domicile UI and pin/expiry policy need integration |
| **CopyQ** | Mature history manager; built-in tab-to-directory synchronization for text/HTML/images | A credible existing alternative if its independent manager/UI is acceptable. Still needs file delivery and Domicile integration; resident cost not measured. [Docs](https://copyq.readthedocs.io/en/latest/synchronize.html) |
| **hashworks/clipdir** | Explicitly designed around one file per entry for ordinary directory sync | Current source lacks atomic publish/fsync; IDs are changing list positions; per-copy dedupe rereads up to 1,000 payload files; no built-in total quota/pins/retention. Needs hardening before use. [Source](https://github.com/hashworks/clipdir/blob/master/src/main.rs) |
| **OnjLouis/Clipman** | Existing encrypted server and rich history synchronization | Linux's offline cache is documented read-only, with server-backed edits disabled; two-second server polling. That fails the required offline capture/edit behavior. This is not XFCE Clipman or yory8/clipman. [Linux manual](https://github.com/OnjLouis/Clipman/blob/main/ClipmanLinux/Manual.html) |
| **davidboulay/Clippy 1.6.7** | Wayland event capture, durable SQLite/files, encrypted text/image peer delivery | Failed delivery stops after finite retries; no persistent outbox/catch-up was found in the delivery path. Headless daemon branch is macOS-only. Not a ready headless NAS archive solution. [Delivery source](https://github.com/davidboulay/Clippy/blob/v1.6.7/clippy/sync.py), [daemon](https://github.com/davidboulay/Clippy/blob/v1.6.7/clippy/daemon.py) |
| **clipcat** | Persistent history and client/server control | Remote control is not automatically a durable offline local queue/replication protocol. Would introduce another manager/protocol without resolving that contract. [Project](https://github.com/xrelkd/clipcat) |
| **Slackadays/Clipboard** | File-backed clipboard histories | Its remote sharing is OSC52, not proven offline history sync; current release/project documents development constraints and a Wayland problem. [Project](https://github.com/Slackadays/Clipboard) |
| **wl-clip-persist** | Keeps the current selection after its source app exits | Domicile already covers that use; RAM selection persistence is not reboot history or synchronization. [Project](https://github.com/Linus789/wl-clip-persist) |

Clipdir is evidence that the file-per-entry architecture already exists, not justification to invent the same tool. Two specific source problems matter: `list` numbers current positions and `decode` resolves positions again, so a new copy while the picker is open can return a different entry; `File::create` exposes the final filename before `write_all` completes, so a synchronizer can observe a partial entry. A hardened directory backend could ultimately be better for a larger NAS archive, but it is more work than a bounded local store plus backups today.

## Kitty and native Nvim are separate clipboard producers

For native remote Nvim, text copies travel through Nvim's clipboard provider and its terminal connection to the Zenbook's Kitty, then into Domicile. hc is absent from that path. Server-side `wl-paste` is not a view of the laptop clipboard. Clipboard history replication begins after the local clipboard receives the copy; it must not depend on which transport the originating application used.

The separate [native Nvim clipboard proof](/tmp/dotfiles-followup-20261203/nvim-native-clipboard.md) exercised an actual Nvim 0.13 native RPC-to-PTY route: `yy` and `dd` produced local-UI OSC52 clipboard writes, and provider-cache `p` issued no clipboard read query. Its continuation through real Kitty/Wayland/Domicile remains source-verified rather than a live-desktop test.

Kitty's OSC5522 protocol supports arbitrary MIME types. Since 0.42.2 it can remember permission per program/TTY; since 0.44.1 user-triggered paste events can carry one-time authorization for reading the chosen MIME data. That can improve image/rich-data paste without repeated prompts, but an existing OSC52 Nvim provider does not become an OSC5522 implementation by changing Kitty settings. Neither protocol is a history synchronization service. [Kitty clipboard specification](https://sw.kovidgoyal.net/kitty/clipboard/).

Capture the ordinary clipboard rather than PRIMARY, so browser highlights do not flood the history. Replicated entries must **not** write either active selection. Selecting an old entry is an explicit local action; local dedupe may then promote it. This avoids both remote selection replacement and sync echo loops.

One integration acceptance test concerns recognized sensitive markers. Released wl-clipboard detects `x-kde-passwordManagerHint` and marks that capture sensitive; cliphist skips it. Domicile's inspected `Contents` retains only text and one image and restores only those MIME offers, with no field for the marker. **Source inference:** restoring a native history entry could remove its original marker before an external persistent watcher sees the restored selection. Test with synthetic marked content in the dedicated Domicile pass; this is not a claim about a real copied secret. [wl-paste source](https://github.com/bugaevc/wl-clipboard/blob/v2.3.0/src/wl-paste.c), [Domicile Contents](https://github.com/cprussin/domicile/blob/a7bd6e7092fd/platform/core/host/src/clipboard.rs).

## Measurements and their limits

Official cliphist v0.7.0 Linux amd64 release binary, SHA256 `d21ca6846bd25f7bd2dabb157912e2e07226db76be32885bc53d7f27db98d08a`, tested on Strix with isolated runtime/config/cache and synthetic payloads only. Functional checks passed: leading/trailing whitespace and UTF-8 round-trip; PNG round-trip; 4 MiB binary round-trip; recent dedupe; three-entry cap/old-entry eviction; sensitive-state skip. An 8 MiB input returned success but added no entry, confirming the hardcoded size rejection.

| Isolated operation | Measured elapsed time |
|---|---:|
| Store 39-byte UTF-8 text | 3.4 ms |
| Store 68-byte PNG | 2.0 ms |
| Store / decode 4 MiB binary | 8.7 / 2.6 ms |
| Read-locked copy + fsync of 8 MiB database | 3.7 ms |
| Store with a 150 ms external shared lock | 160 ms, successful |
| Store with a shared lock held 1.25 seconds | Failed: `opening db: open db: timeout` |

Those are single synthetic invocation timings, not client latency percentiles, idle watcher memory, Wi-Fi throughput, battery measurements, or large-history guarantees. They support the storage choice and expose a real locking constraint. The first harness recorded `wait4.ru_maxrss`, but that included inherited Python memory before exec; those figures are deliberately **not** reported as cliphist's memory usage.

A separate repeated resource proof measured `/proc/<pid>/status` **after the executable became cliphist**, avoiding that pre-exec problem. Each case ran 20 times against a small synthetic history; elapsed times include the 250-microsecond observer's overhead. VmHWM observations may miss a final short peak, so they are observations rather than guaranteed memory ceilings.

| Store input | Repeated elapsed p50 / p95 | Observed per-process high-water RSS range |
|---|---:|---:|
| 39 bytes | 1.57 / 2.39 ms | 2.75–2.90 MiB |
| 4 MiB binary | 8.24 / 9.98 ms | 16.5–22.5 MiB |
| Rejected 8 MiB binary | 8.13 / 9.16 ms | 18.5–28.2 MiB |

These short-lived processes exit after the copy; these are not idle resident histories. The rejected-input result confirms transient allocation still occurs before size rejection. No installed/cached CopyQ or Syncthing executable was found on Strix, so neither was installed merely for a comparison number. A private headless cached Weston 16 instance was tried for a watcher-idle proof, but it does not advertise the required data-control protocol: `wl-paste --watch` exited accordingly. Weston exited cleanly. This is a testbed limitation, not evidence against Domicile's documented data-control support, and no idle-watcher memory/CPU claim is made.

Reproduction scripts: [storage proof](/tmp/clipboard-sync-proof-20261203.py), [snapshot/lock proof](/tmp/clipboard-snapshot-proof-20261203.py), [resource proof](/tmp/clipboard-resource-proof-20261203.py), [private watcher attempt](/tmp/clipboard-watcher-resource-proof-20261203.py). Raw receipts: [storage JSON](/tmp/clipboard-sync-proof-result-20261203.json), [snapshot JSON](/tmp/clipboard-snapshot-proof-result-20261203.json), [resource JSON](/tmp/clipboard-resource-proof-result-20261203.json). These are temporary experimental artifacts, not deployed fleet code.

## Next proofs before implementation

1. Choose a **Domicile-side history UI contract**: opt-in native durable storage, or a native panel backed by an external persistent store. A second invisible database alone does not meet the user experience.
2. Pin cliphist/wl-clipboard versions and decide accepted text/image limits, overall disk quota, expiry and protected entries. Preserve full payloads and MIME metadata; never synchronize UI previews.
3. Stress snapshot publication against text/image captures, wipe/compact and concurrent picker reads. Bound lock duration below the writer timeout; if that cannot be guaranteed, queue/retry capture or change the backup API rather than dropping copies. Measure peak/transient memory with a method that excludes the test harness.
4. Prove disconnected capture, process/session restart, reboot, reconnect with **no subsequent copy**, interrupted/resumed upload, and another copy while a previous replica is in flight. Acknowledge the exact published generation so a newer change cannot be cleared accidentally.
5. Test explicit deletion versus local eviction and NAS retention separately. For an archive, retain a pending item until its transfer is acknowledged; trimming the only unsynchronized local copy would violate that archive contract.
6. Exercise text/image/rich-copy MIME offers, native-history restore, sensitive hints, and explicit local history selection through a private test compositor. Keep live Zenbook untouched until the authorized seat pass.

No clipboard daemon is being added now. The concrete project finding is that native memory history replaced the earlier durable local backend; restoring durability plus a NAS replica is feasible, but currently needs an explicit Domicile/backend boundary and a small, tested backup/delivery integration.
