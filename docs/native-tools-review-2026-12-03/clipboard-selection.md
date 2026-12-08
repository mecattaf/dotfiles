# Clipboard utility selection and the actual two-year history

3 December 2026. Read-only history/source research plus isolated synthetic
tests on strix-coordinator. No Zenbook contact, real clipboard/history reads,
clipboard writes, fleet service installation, activation or agency changes.

## Recommendation

**Use Clipvault as the persistent local Wayland history backend, built from
released v1.3.0 source against the fleet's current SQLite, and SQLite's own
`sqlite3_rsync` for the NAS replica.** This is a better fit for the newly added
NAS replication requirement than unchanged cliphist 0.7 plus custom bbolt
snapshot locking. It is not a claim that the whole Domicile UI and reconnect
delivery integration is already implemented.

Latest requirement: **all offline copies must still reach NAS after reconnect**.
Therefore use the simplest complete-history contract: disable automatic count
and age eviction locally and retain the same full history on NAS. The default
rolling-history settings do not meet that requirement. The exact zero-valued
options are source-verified and runtime-tested below; this changes the earlier
bounded-replica recommendation.

Clipvault keeps the useful cliphist model: `wl-paste --watch` supplies clipboard
events; a short-lived CLI stores them; list/get operations let the desktop own
the picker. It is specifically designed for Wayland, stores text/images/binary
bytes, and has released configurable size/count/age controls. Its SQLite WAL
backend supplies an established live-backup/replication mechanism without
holding cliphist's external bbolt lock while copying. A new copy does not need
NAS connectivity. [Project](https://github.com/Rolv-Apneseth/clipvault),
[released v1.3.0](https://github.com/Rolv-Apneseth/clipvault/releases/tag/v1.3.0),
[released CLI controls](https://github.com/Rolv-Apneseth/clipvault/blob/v1.3.0/src/cli.rs),
[WAL initialization](https://github.com/Rolv-Apneseth/clipvault/blob/v1.3.0/src/database/mod.rs).

The recommendation is the **source package described below**, not the upstream
prebuilt release binary unchanged. Actual packaging and behavior were tested.

## Yes: Vicinae was the other actual history manager

The precise review window is December 3, 2024 through December 3, 2026. The
history search covered all Git refs and actual home/module/host declarations;
earlier research mentions and copied plugin documentation were not treated as
deployed utilities.

| Date / source | What actually changed |
| --- | --- |
| Start-of-window baseline, `9f75ebb1` (November 23, 2024) | Sway already ran separate text/image `wl-paste --watch cliphist store` handlers and Mod+V used `cliphist list → rofi → cliphist decode → wl-copy`. Its May/July 2024 introduction predates the exact two-year window but is the baseline carried into it. |
| October 2025, `a808e12a`, `031ac682` | Separate cliphist systemd services were present and later cleaned out as startup configuration evolved. A service-file deletion alone does not establish backend retirement. |
| November 11, 2025, `dec021d0` | Mod+V changed to `dms ipc call clipboard toggle`. Both cliphist watchers remained. This proves a DMS clipboard **UI binding**, not an independent persistent DMS backend replacing cliphist. |
| November 11, 2025, `5ef1e4b7` / `0954e5d6` | Vicinae server and app-launcher binding were added. Cliphist capture remained. These commits do not yet prove Vicinae was the selected clipboard backend. |
| March–September 2026, `03a49294` / `7ac0590b` | Cliphist stayed; the later repair replaced the dead rofi picker with fzf in Kitty. This was a frontend repair, not another storage manager. |
| October 7, 2026, `bab72378` | Sway+Vicinae explicitly enabled Vicinae's own clipboard monitoring, password-hint exclusion,86400-second ordinary eviction and preserved tagged entries. This really was another disk-backed history backend, with no second cliphist watcher. |
| November 8, 2026, `486cc5aa` | Domicile-only migration removed Vicinae/legacy clipboard declarations. Current Domicile memory history does not preserve those disk-history/retention features across reboot. |

Primary source anchors:

- [Baseline Sway source](https://github.com/mecattaf/dotfiles/blob/9f75ebb1/dot_config/sway/config), lines57–58 and179.
- [DMS binding change](https://github.com/mecattaf/dotfiles/commit/dec021d0), lines54–56 and119–123 in the Scroll config.
- [First Vicinae launcher change](https://github.com/mecattaf/dotfiles/commit/5ef1e4b7).
- [Explicit Vicinae clipboard declaration](https://github.com/mecattaf/dotfiles/blob/bab72378/home/vicinae.nix), provider clipboard preferences.
- [Domicile-only retirement](https://github.com/mecattaf/dotfiles/commit/486cc5aa).

The original October 7 user message explicitly selects Vicinae's built-in
clipboard: [Codex journal line1765](/home/tom/notes/journal/2026/10/07/chats/codex/rollout-2026-10-07T13-06-33-01a1160b-2c65-7923-8983-d7eacb5291e2.jsonl:1765).
October 26 explicitly requires the local client history to work offline:
[Claude journal line1990](/home/tom/notes/journal/2026/10/26/chats/claude-work/fa2c2624-c56e-4c95-bf67-4a0bdac88330.jsonl:1990).
The current NAS-replica request adds replication to that offline ownership; it
does not move the copy/paste path onto NAS.

The current two-year configuration search found no evidence that CopyQ,
clipman, clipcat, clipse or Clipvault were installed history backends here.
Some broad keyword hits were copied Neovim plugin docs mentioning `pngpaste`,
not evidence of a clipboard manager. This is a source-search conclusion, not a
claim about every program ever run outside dotfiles.

## Why select Clipvault now?

| Candidate | Decision for this setup |
| --- | --- |
| **Clipvault 1.3.0 source + current SQLite** | Preferred Wayland/CLI backend for persistent local history and native live NAS replication. No additional launcher or TUI is required. |
| Cliphist 0.7 | Proven small local backend, but fixed5,000,000-byte cap and no native backup/sync interface; prior tests demonstrated external snapshot locks can block/drop stores. |
| Pinned newer cliphist master | Can raise its cap and adds useful metadata/expiry. Still bbolt, with the same external snapshot-lock integration to solve. Valid fallback if retaining existing tooling is preferred; not selected over the SQLite-native replication path here. |
| Vicinae | The actual former alternative and source of pins/retention behavior. Reintroducing a whole retired launcher merely for its backend conflicts with the intended Domicile-owned UI. |
| Clipcat | Its own current documentation still calls Wayland support experimental. Its client/server RPC is not automatically an offline replication queue. [Project](https://github.com/xrelkd/clipcat). |
| Clipse | Supports images, pins, a TUI and CLI, with event-driven Wayland handling. Its JSON history plus image-file directory still needs consistent multi-file replication; the built-in TUI is not the selected Domicile UI. [Project](https://github.com/savedra1/clipse). |
| CopyQ | Mature alternative with rich controls and directory-sync support, but not Wayland-specific and adds another manager/UI stack. It remains credible if those richer features become the priority, not the smallest native fit. [Sync docs](https://copyq.readthedocs.io/en/latest/synchronize.html). |

Clipvault's default cap is still 5,000,000 bytes. It must be explicitly raised
to the tested 32 MiB image limit matching current Domicile; the test used
`--max-entry-length 33554432`.
Its defaults of 1000 entries and 14 days are also policy choices, not a promise
that every copied item is retained forever. The data directory default is
`$XDG_DATA_HOME/clipvault.db`, rather than treating personal history as cache.
[Released defaults](https://github.com/Rolv-Apneseth/clipvault/blob/v1.3.0/src/defaults.rs).

## The useful native synergy: SQLite replicates its own live database

`sqlite3_rsync ORIGIN REPLICA` accepts local or SSH-remote paths and replicates
a consistent origin snapshot while other processes can keep writing to the
origin. The replica can remain readable; it is not writable during replication.
It transfers changed pages efficiently. Both ends need the executable; `--exe`
selects an explicit remote Nix-store executable if necessary. This is SQLite's
own protocol, not ordinary rsync copying an open `.db`/`-wal` pair.
[Official tool](https://www.sqlite.org/rsync.html).

Pinned Nixpkgs already provides it as **`pkgs.sqlite-rsync` 3.53.3**, separately
from ordinary `sqlite3`. The Strix realization fetched 638 KiB and occupied about
1.2 MiB; no fleet service was installed. Both build-host free-space checks had
444 GiB available. The tool uses SSH as its intended remote command channel;
Tailscale supplies reachability. It need not go through hc, and no clipboard
archive should be attached to a terminal's lifetime.

For the latest requirement, keep the full unpruned origin and replicate that
same full history. This does not provide asymmetric NAS-only archiving: an
explicit local delete/clear can be reflected in the next replica. Local capture,
native desktop history selection and NAS replication are separate responsibilities.
Replication never writes either machine's active clipboard selection.

A small reactive delivery integration is still necessary: remember pending
changes, coalesce copies, retry a failed delivery after reconnect even if there
is no new copy, and avoid clearing a newer pending generation after an older
snapshot finishes. SQLite's tool handles database consistency; it does not
provide that event/retry supervisor. No such supervisor was implemented here.

## The smallest complete offline-sync contract

Use the released flags **`--max-entries 0 --max-entry-age 0s`**. This is not
guesswork about zero: v1.3.0 only calls `trim_entries` when max_entries is
nonzero, and only deletes by age when max_age seconds is nonzero. A private
runtime proof stored 1006 unique payloads, including one artificially ancient
row, and retained all 1006 with zero modes. Native SQLite replication then
copied all 1006 to the second database with integrity `ok`.
[Released store branches](https://github.com/Rolv-Apneseth/clipvault/blob/v1.3.0/src/commands/store.rs).

Minimal mechanism:

1. A tiny capture handoff marks `dirty` **before** storing, under the same short
   local lock used when the worker claims that marker. Hold it through local
   store completion, never through network transfer. A crash after DB commit
   cannot then fall into a commit-before-dirty gap.
2. One systemd path/service pair notices either `dirty` or a previously claimed
   marker left by a crash. Under that lock, the worker claims the marker by
   rename, then releases the lock before native `sqlite3_rsync` starts.
3. If another copy occurs during transfer, it creates a new dirty marker. A
   successful transfer removes only the claimed marker and processes the new
   one. A failed transfer retains pending state and uses bounded retry/backoff.
4. The path conditions are checked again after the worker stops, closing the
   event/exit race. Persist both DB and pending/claimed markers. Login and NAS
   reconnect should also request catch-up, even if a wake marker is absent.

This is one pending-sync state and one native sync command, not a per-clip
outbox or a custom merge protocol. No network request belongs in the local
clipboard store path. It still needs an implementation and reconnect/kill/reboot
test; the mechanism above is a proposed contract, not shipped code. Native
systemd supervision can supply retry/backoff; no recurring full-history scan
or custom transport is needed. A failed transfer must not cause an immediate
path-trigger busy loop: pending retry needs deliberate service/backoff behavior.
[Native path activation semantics](https://www.freedesktop.org/software/systemd/man/latest/systemd.path.html).

The tradeoff is local disk growth: the laptop also keeps the full history.
Given that it is the only origin, its picker can always read locally; it does
not have to search NAS for its own older history. Content deduplication retains
each distinct payload, not a separate event record for every identical copy.
Sensitive/whitespace and configured payload exclusions still apply. The test
used a 32 MiB per-entry bound; `--max-entry-length 0` also disables that bound
in source, but reads whole input and can use substantially more memory. Do not
promise arbitrary-size captures under a fixed memory ceiling.

A native SQL threshold deletion cannot produce both a bounded local store and
an ever-growing NAS archive with this full-replica algorithm: the next replica
would also delete those origin rows. Adding a watermark plus selective NAS
ingest/retention is a different archive design. Avoid it unless local storage
growth actually becomes a problem or that asymmetric policy is explicitly
chosen. Explicit manual deletion should have a documented scope before it is
exposed in the UI.

## Packaging correction qualified, not merely proposed

The official 1.3.0 prebuilt binary wrote SQLite version 3.51.1 into a fresh
synthetic DB header. That predates the WAL-reset race fix in 3.51.3. SQLite's
own documentation identifies concurrent connections/checkpointing as the
affected class, so that binary should not be deployed unchanged for this
replication design. [SQLite's explanation](https://www.sqlite.org/wal.html#walreset).

The released source was built using the fleet's pinned Rust/Nixpkgs and
SQLite 3.53.3. Standard `LIBSQLITE3_SYS_USE_PKG_CONFIG=1`, plus pkg-config and
SQLite build inputs, overrides libsqlite3-sys's bundled library; no Clipvault
source fork was needed. [Supported build switch](https://github.com/rusqlite/rusqlite/blob/v0.38.0/libsqlite3-sys/build.rs).

The source build passed its 7 unit tests and 17 integration tests. The resulting
binary was tested again; its DB header confirms writer version 3053003,
SQLite 3.53.3. Recipe:
[clipboard-clipvault-linked-sqlite-20261203.nix](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/probes/clipboard-clipvault-linked-sqlite-20261203.nix).
Output:
`/nix/store/zngnbc1lzzbanbd0khyxqyk9x4mi5hy2-clipvault-linked-sqlite-proof-1.3.0/bin/clipvault`.

## Measured proofs on Strix

All experiments ran through target-side `runtime-test`, with private HOME/XDG,
only synthetic payloads and private local databases. Neither Wayland nor a
live clipboard was needed to exercise storage and SQLite replication.

| Linked source build test | Result |
| --- | --- |
| Whitespace/UTF-8 text | Exact byte round-trip through CLI |
| Valid 1920×1080 PNG, 6,230,661 bytes | Exact byte round-trip,64.6ms store in this run; exceeds released cliphist's cap |
| 32 MiB binary | Exact byte round-trip,176.6ms store in this run |
| Beyond configured 32 MiB bound | Omitted without truncation; returns success, so the configured boundary must be understood |
| DB permissions/journal | 0600, WAL |
| Active read transaction plus five stores | All succeeded,3.55–9.55 ms each; no bbolt-style external-lock timeout |
| Native replication of roughly 80 MB DB plus 35 concurrent stores | All stores succeeded; replica integrity `ok`; local replication 65.3 ms |
| Second replication after writes settled | Exact logical IDs/payload hashes, 43 entries; about 26 KB transferred for 79.7 MB DB |
| 8 MiB eviction/VACUUM while reader remained | Success, 54.7 ms; one entry retained |
| Four writers, 240 stores, three-entry cap | Zero failures,correct final count,integrity `ok` |

These are local storage/protocol measurements, not WAN bandwidth or Zenbook
latency predictions. The first fixture used a guessed SQL table name and failed;
it was corrected to inspect the synthetic schema. That initial log is retained.
No product code was changed to satisfy the fixture.

The tool is event-driven on Wayland but not cost-free per copy. Source fully
decodes images to produce metadata. It also uses a content-unique SQLite index;
the synthetic 6.2 MB PNG plus 32 MiB binary produced roughly 80 MB database storage,
so logical payload bytes are not a disk-quota estimate. Deleting enough data
can trigger VACUUM and a database rewrite. Do not constantly refresh its list
from a desktop panel; refresh on actual history changes or when opening it.
[Store implementation](https://github.com/Rolv-Apneseth/clipvault/blob/v1.3.0/src/commands/store.rs),
[image decoding](https://github.com/Rolv-Apneseth/clipvault/blob/v1.3.0/src/utils.rs),
[database queries](https://github.com/Rolv-Apneseth/clipvault/blob/v1.3.0/src/database/queries/mod.rs).

Resource receipts and final linked-build numbers are saved alongside this
report. They measure short-lived store processes, not idle watcher/Domicile
memory or battery use. No real Wayland capture, physical seat, disconnected
SSH retry, power-loss recovery or native-history UI integration was claimed.

For the final linked build, 10 text-store samples and 3 samples for each PNG
size gave:

| Input | Store median | Observed per-process high-water RSS |
| --- | ---: | ---: |
| 42-byte text | 4.88 ms | 10.95–11.29 MiB |
| 1920×1080 PNG, 6.23 MB | 53.4 ms | 47.3–47.9 MiB |
| 3840×2160 PNG, 24.90 MB | 153.8 ms | 148.1–148.2 MiB |

The sampler reads `/proc` only after exec, avoiding inherited Python RSS.
It can miss a very short final peak; the values are observations rather than
hard memory ceilings. These store processes then exit. This is not a daemon
keeping 148 MiB resident or continuously decoding every saved picture.

There is **no v1.3 CLI option to disable image metadata generation at store
time**. Choosing non-preview list fields only changes list output. The current
store always calls full `decode_image()` to obtain dimensions. Its existing
image library provides `ImageReader::into_dimensions()`, so a header-only
metadata path is a plausible upstream improvement without changing retained
bytes. It was not implemented, benchmarked or assumed here.
[ImageReader API](https://docs.rs/image/0.25.8/image/struct.ImageReader.html#method.into_dimensions).

NAS readers do not need to stop or reopen their process for each replication.
SQLite's tool explicitly permits read queries on the replica while it copies;
only replica writes are excluded. A picker should issue read-only queries and
end its old read transaction before requesting the new generation. It should
not run a storage/migration command against that destination during transfer.
The `clipvault list` path calls database initialization, so strict read-only
NAS browsing should use a deliberately read-only connection rather than assume
that every Clipvault command is read-only. This is a UI/backend integration
choice, not a requirement for a second NAS clipboard daemon.

## Remaining explicit boundaries

- Domicile's current memory panel does not automatically show an external
  persistent DB. The dedicated desktop pass must integrate local history and
  selection using complete payloads, not save truncated native previews.
- Native pins/tags and a total disk-byte quota were not found in Clipvault's
  CLI. Do not promise Vicinae's preserved-tag behavior until that policy exists.
  Per-item/count/age limits do not provide an exact overall disk quota; the
  content index and WAL add storage, and VACUUM is extra work.
- Optional focused-window filters need the matching foreign-toplevel protocol;
  do not assume all such filters work on Domicile without checking support.
- Both the current selection and recent history work locally while offline;
  NAS backup completion and browsing older NAS history are separate features.
- Automatic count/age eviction must remain disabled for the new complete
  offline-capture contract. A rolling cap would again permit unsent losses.
  Explicit deletion, excluded content and per-entry size policy are separate.

The recommendation therefore replaces a problematic backup primitive with
maintained native SQLite replication, while keeping desktop ownership and
delivery policy explicit. No fleet declarations changed in this research lane.
