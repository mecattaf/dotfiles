# Native tools review and open seams — 3 December 2026

This continues the [earlier terminal/editor pass](terminal-editor-followup-2026-12-03.md).
Tom's rule is to configure the selected tools' existing features before adding
another mechanism. The same rule requires checking what a native option
actually guarantees: similar names do not justify removing useful guards.

All new runtime work ran on strix-coordinator with target-side `runtime-test`.
No Zenbook transport, compositor, live clipboard or terminal was touched.
No fleet generation was activated. Agency implementation and the separate
Domicile switching work remain outside this pass.

## The open seams for today's update

| Area | What is established | Remaining seam |
| --- | --- | --- |
| Native fish, Atuin retirement, Huion gate | PR829's implementation and full client build passed; native prompt works with both installed fish versions | Adopt normally. Existing shells retain loaded old functions until a fresh shell. Huion's live start-prevention is for the current boot; durable off state comes from the declaration. |
| Native hc terminal route | PR826's private lifecycle tests and earlier combined build passed | Install NAS's compatible `hc-station connect` helper before changing the seat launcher. Existing outer-SSH windows do not change transport merely because files update; attach to the same NAS station deliberately rather than starting duplicate harnesses. |
| Native remote Nvim | Built-in persistence/reconnect, unsaved named/unnamed buffers, Kitten SSH and clipboard writes passed private tests | Separate OS-window/native-hold, corrected dependency build, real SSH lifecycle and in-hc clipboard checks pass. Physical seat workflow remains untested. |
| Clipboard backend | [PR833](https://github.com/mecattaf/dotfiles/pull/833) declares released Clipvault/current SQLite and persistent client capture; combined client/NAS builds pass | Source is ready, not activated. NAS utility/profile and private replica directory must be adopted first. |
| Clipboard delivery | Eleven real generated-unit VM scenarios pass, including offline retry without a new copy, concurrent stores, parent death and reboot | Physical clipboard MIME acceptance and typing during catch-up remain unmeasured; the independent SSH flow still shares WLAN. |
| Domicile clipboard | Native text/image copy, native history restore and Clipvault coexistence passed a private Domicile test | Durable Clipvault history still needs picker integration. Physical Chrome/browser/Nvim-to-seat clipboard acceptance remains an attended check. |
| Native hc image transfer | Native upload into the same core through a separate SSH connection passed bytes, identity and lifetime checks | Resolve 8 MiB versus 32 MiB policy, terminal-owned lifetime and real harness image import; do not blindly move bulk bytes onto the interactive machine connection. |
| Small native-tool fixes | Navidrome HTTP/API validation (PR830), utility activation ordering and artifact URI encoding (PR831), and native Tailscale preference ordering (PR832) have focused proofs | Source is prepared; full client/NAS generations and seven relevant checks passed in the combined qualification. No activation. |
| Remote links and HTML | Local scrollback remains local; existing web policy selects Chrome | NAS file identity, a private reachable HTML URL and Domicile-browser routing still need deliberate integration; a file:// link is not a client-accessible NAS URL. |

The combined branch is a qualification snapshot, not an instruction to
overwrite newer work. Its baseline is current origin/main c8cfe3a3, which
already contains the parallel agency pin 010ac69 and the newer Domicile/Imagine
a7bd/3d125 pair. The NAS physical checkout cdf6dcc8 is an older ancestor, not
unpublished newer work. Preserve any subsequent work and build the actual
chosen update target on Strix. Both full client and NAS generations built
at combined commit 652ffaf9,
including the clipboard backend/delivery source. Seven relevant checks built
successfully, and `nix flake check --no-build` evaluated all checks.
This is not an end-to-end physical desktop test. The complete suite was not
realized: earlier whole-suite failures in domicile-airpods-policy and dsh-mnemon
were outside this scope; the named relevant checks were built.
[Exact qualification receipt](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/complete-native-candidate-qualification.json).

### The typing question remains a field check

The controlled Strix comparison measured about 20–21 ms for the previous
outer-interactive-SSH path versus native hc median 2.768 ms/p95 3.546 ms. That
optimization is repeatable in the private fixture. The same interactive SSH
packet pacing was already present before the Domicile refresh, so it does not
explain the timing of the regression. The original Zenbook onset is still
unproven. Wi-Fi can add materially more delay than wired Strix; prior LAN and
Tailnet echoes both had about 63 ms p95 and 91 ms maxima, with common-path stalls.
The smooth local Kitty observation continues to weigh against a general
Domicile typing stall. The physical comparison after the authorised update
remains the step that resolves how much the native route changes daily typing.

## Clipboard: local history, one-way native database replication

**Recommended utility: Clipvault, built from released 1.3.0 source against the
current Nix SQLite.** The actual older alternative in dotfiles was Vicinae's
disk-backed history. Earlier DMS integration changed the picker while cliphist
watchers still performed capture. There is no configuration-history evidence
that clipman, CopyQ, clipcat or clipse were the installed backend here.

The selected shape is:

```text
Zenbook copy → normal Domicile clipboard
           ↘ Clipvault local persistent history → sqlite3_rsync → NAS replica
```

Only Zenbook creates history. Native Clipvault commands can read its full
local database offline; durable Domicile picker integration remains separate.
NAS needs no clipboard manager, active selection or GUI. Restoring
an old item is an explicit client action. Replication does not set the active
clipboard and is independent of whether the source was a browser, Kitty/hc or
native remote Nvim.

### Keep unsent history rather than building an outbox

Released flags `--max-entries 0 --max-entry-age 0s` genuinely disable automatic
count/age eviction. A private test retained 1006 distinct entries, including an
ancient entry, and replicated all 1006. That avoids losing offline entries to a
rolling 750/1000-entry cap. Identical payloads deduplicate; this is content
history, not a separate audit event for every identical copy.

SQLite's own `sqlite3_rsync` copies a consistent snapshot while local stores
continue. NAS readers can continue too; the replica is not a second writer.
This is not ordinary rsync copying an open `.db`/`-wal` pair. An approximately
80 MB test database replicated during 35 concurrent stores without failed stores;
a subsequent mostly unchanged copy transferred about 26 KB. These are private
component measurements, not WAN throughput promises.

The qualified glue in PR833 is small and reactive:

1. A local handoff marks pending before the durable store, with a short local
   lock shared with the worker's claim operation. It never waits for NAS.
2. One worker atomically claims pending work, releases that lock, then invokes
   native SQLite replication over its own SSH connection.
3. New copies during transfer create fresh pending work. Success clears only
   the claimed generation; failure leaves it for native supervised retry.
4. User-manager startup catch-up and retries work without another copy event.
   Persist the database directory, including WAL/SHM companions, and pending
   state. An already lingered manager need not restart on every login.

Native systemd path/service activation and restart/backoff own supervision;
there is no custom database transport, conflict resolver, scheduler or per-entry
ledger. The actual generated units passed 11 scenarios in 45.33 seconds in a
disposable Strix NixOS VM using native SQLite over private SSH. That includes
16 concurrent captures during paused transfer, the final-exit race, native
Clipvault continuing after its Python parent dies, claimed-only reboot and
missing-origin preservation. The store and transfer children inherit their
respective lock fds. No empty source is initialized to make sync succeed.
The watcher-lifetime fixture replaces wl-paste with an environment recorder;
the separate inner-Domicile proof covers real Wayland coexistence.
[Source/test receipt](native-tools-review-2026-12-03/clipboard-history-source-receipt.md),
[independent source review](native-tools-review-2026-12-03/clipboard-source-independent-review.md).

The main tradeoff is disk growth on the laptop, because it retains its own
history. Explicit deletion propagates to the replica on the next capture,
user-manager startup or explicit idle sync; arbitrary native CLI mutations
do not mark a new capture. A bounded laptop cache plus an ever-growing NAS archive would require another retention/ingest design;
it is not what full database replication provides.

### Other real drawbacks

- The prebuilt upstream binary bundles SQLite 3.51.1, before the relevant WAL
  fix. The tested Nix source build links SQLite 3.53.3 and passed 24 upstream tests
  plus the synthetic proofs; no Clipvault source fork was necessary.
- Raise the default 5,000,000-byte item cap explicitly. The tests used 32 MiB.
  The released tool can return success when an oversized input is omitted;
  exit 0 alone is not proof every arbitrary copy entered history. Pins, a total
  disk-byte quota and the final payload/omission policy remain explicit seams.
- A roughly 25 MB 4K PNG took about 154 ms and 148 MiB transient memory because the
  tool decodes the full image for metadata. Text stores were about 4.9 ms and
  11 MiB short-lived memory in that control. This is capture-time work, not an
  idle history-refresh loop. There is no CLI switch disabling that decode;
  a header-only upstream image-reader API is a possible future improvement.
- Native Domicile history and Clipvault history currently have different IDs
  and storage. Adding a database does not automatically make older rows appear
  in the existing native picker after reboot.

See [selection/history/source-build report](native-tools-review-2026-12-03/clipboard-selection.md)
and [independent sync contract review](native-tools-review-2026-12-03/sync-contract-review.md).
Native offline listing/restoration and delivery controls are documented in
[the source integration](https://github.com/mecattaf/dotfiles/blob/2746609ad15cd0a9ca258b6d24599552d66598f2/docs/clipboard-history.md).

### What macOS does

Apple exposes recent clipboard history in Spotlight, with configurable
30-minute, 8-hour or 7-day visibility. Universal Clipboard is a separate nearby
device handoff for a short-lived copied item; it is not a durable history
archive or an offline NAS catch-up queue. [Apple Spotlight settings](https://support.apple.com/en-bw/guide/mac-help/mchl54d95e8a/mac),
[Apple Universal Clipboard](https://support.apple.com/en-ca/guide/iphone/iph220ea8dca/27/ios/27).

Third-party Paste is closer to the desired experience: history lives locally
on devices and also synchronizes through the user's private iCloud account.
The useful model is local history first, remote persistence in the background.
Here one origin lets us use a simpler one-way SQLite replica.
[Paste's storage/sync description](https://pasteapp.io/help/where-paste-stores-your-data).

### Domicile coexistence was tested

A private inner-Wayland Domicile session using the deployed a7bd/1ceb pairing
captured synthetic text and PNG into both native history and linked Clipvault.
Normal paste remained byte-exact. Public native history restoration worked
after the source exited. Database replication left the active selection and
native history unchanged; stopping the sidecar left ordinary copy/paste working.

There is an existing Domicile caveat: closing an ordinary copy owner clears
that live selection, while both histories retain its bytes. Explicit native
history restoration works. The SDK's stale `current=true` flag may complicate
the existing picker in that case; that UI path was not driven. This is not a
Clipvault regression, and retaining the active selection is not the NAS goal.
Nested browser clipboard plumbing also differs from the physical backend, so
the real Chrome/browser/Nvim seat workflow still needs its eventual client check.
See [coexistence proof](native-tools-review-2026-12-03/domicile-clipboard-coexistence.md).

## Nvim: use built-in recovery

The maintainer explicitly implemented disconnect recovery in merged PR42773
and retained-tunnel/session-menu improvements in PR42985. Both are already in
the selected pin. Current upstream's SSH runner and TUI lifecycle source were
byte-identical to that pin when checked; this is not a missing new plugin.

Use the native `:connect` picker. A still-usable retained local tunnel supports
the fast reconnect path; the local orphan tunnel has an 8-hour idle lifetime.
After a genuinely lost connection, the documented fallback is `:connect ssh://nas`,
then `:connect` on NAS to select the previous editor. Dirty named and unnamed
buffers survived the actual private tests. [Native reconnect documentation](https://neovim.io/doc/user/gui/#remote-ssh-reconnect),
[merged reconnect work](https://github.com/neovim/neovim/pull/42773),
[retained-session menu work](https://github.com/neovim/neovim/pull/42985).

The local TUI can exit after the tunnel breaks. It returned 0 both for that
failure and for intentional `:qall!`, so an exit-code retry loop would be wrong.
Kitty's native `--hold` keeps the terminal window and returns to configured
local fish. The private test manually invoked native reconnect in the same
PTY/hold owner, recovered the same NAS editor PID and unsaved buffers, and
confirmed intentional quit did not automatically reopen it. This is a window
lifetime choice; Neovim still owns session recovery. Domicile switching remains
the separate presentation pass.

Native Nvim yank/delete emitted valid clipboard writes in the candidate tests;
that does not mean the user's currently running Zenbook Nvim is fixed. Ordinary
Nvim `p` uses the selected provider's copy cache; Kitty user paste uses the
client clipboard. Local Nvim scrollback and the in-hc `EDITOR=nvim` prompt-editor
exception remain separate.
See [same-window and native recovery proof](native-tools-review-2026-12-03/same-window-recovery.md).

Final source review found a lock-file merge error: a duplicated nixpkgs key
shadowed the intended nightly dependency while the overlay referenced a
different existing tree. The correction uses uniquely named Nvim dependency
nodes matching the pinned overlay recipe (nixpkgs619c39f6 and flake-parts
ea2630b), preserves every baseline non-Nvim node/reference, and retains
Nvim8cf5599. A strict duplicate-key parser verified the corrected graph.
Earlier builds remain evidence for their exact snapshots; the corrected
source has its own passing full client/NAS builds and native lifecycle receipt.
The real Kitten/OpenSSH rerun retained the same remote editor PID and unsaved
named/unnamed buffers through resets and local UI termination.
[Corrected Nvim validation](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/corrected-native-nvim-validation.json).
A strict `flake-lock` check now rejects the old duplicate-key regression.
The unrelated pending [PR825](https://github.com/mecattaf/dotfiles/pull/825)
llm-agents/hc 0.1.23 input bump is not included in this qualification.

## hc: native APIs and traffic isolation are separate choices

Native hc already keeps the same viewer/PTY attached while reconnecting the
NAS machine line. In the actual private OpenSSH test, the station, program and
attach PIDs stayed unchanged; NAS work progressed while the client view was
disconnected. Input after the line was known unavailable was discarded, not
silently replayed later. The selected candidate's heartbeat-silence threshold
is 25 seconds and retry backoff reaches 30 seconds, so recovery is not promised
instantaneous. `hc machine connect nas` is a native nudge when needed.

The deeper audit found useful native primitives: pasted images via
`terminal.put`, bounded commands via `machine.exec`, atomic files via
`file.write`, and stable identity/foreground cwd/events/versioned documents.
The existing clean-start guard remains justified: direct API use avoids an
unwanted CLI autostart with a harness's environment. `hc keep` is not network
recovery; it handles a lost program and must not be used to rerun agents.

Two concrete integration candidates are the image-upload leg and
`speak-clipboard`'s current separate lookup/staging calls. Use native ownership
and operations, while retaining NAS-owned path resolution and queue semantics.
Large text/image bytes should not automatically share the interactive line:

| Private constrained test | Typed echo observation |
| --- | --- |
| Shared native machine line, 100 kB/s uplink, 256 KiB upload | Median about 322 ms during 13 upload-active samples; maximum 420 ms. Before upload median 1.32 ms. |
| Independent SSH-T→native hc connect, same core/station | Median 3.81 ms before and 3.10 ms during 120 upload-active samples; no upload-correlated inflation in that fixture. |

These are queue-isolation proofs, not competing measurements of home Wi-Fi.
The independent test does not model two flows sharing a physical radio. It
does show that native hc APIs can be used without creating a second core or
putting bulk bytes in the interactive connection. Current upstream still has
a 350 ms adaptive upload-piece target and no public configuration knob found.

Native put's 8 MiB total cap and terminal-record lifetime differ from the current
32 MiB retained staging helper. Detaching a view preserves the file; removing
the terminal record deletes it. A native file landed 0644 below a 0700 hc state
ancestor, rather than the old0600 file contract. Resolve these semantics and
real harness import before changing the helper.

Other SSH remains purposeful: SQLite's native replication protocol, large
rsync/audio transfers, mandatory fleet-exec guarantees and the isolated bulk
native API connection. A client→NAS association also does not grant arbitrary
reverse NAS→client exec/file access. Do not invent a reverse desktop route from
that assumption.
See [native capability audit](native-tools-review-2026-12-03/hc-native-usage.md),
[independent native upload](native-tools-review-2026-12-03/independent-native-put.md)
and [shared-line measurements](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/native-put-results.json).

## More dotfiles findings, with deliberate exceptions

| Finding | Evidence and scope | Disposition |
| --- | --- | --- |
| Tailscale NAS-peer pre-wait | Exact pinned 1.98.8 and NAS 1.98.10 accepted current host static preferences offline/unenrolled with zero peers | Fixed in [PR832](https://github.com/mecattaf/dotfiles/pull/832); preserves flags/security and removes up to 120 s unnecessary boot/switch delay. Not steady typing. |
| Navidrome scan false completion | Exact fish 4.7.1/4.8.1 fixtures returned success after timeout/API failure and misread valid pretty JSON | Fixed in [PR830](https://github.com/mecattaf/dotfiles/pull/830): eight tests/17 cases pass on both versions. |
| Private utility watcher activation | Locked Home Manager DAG reloaded systemd before writing private paper/speech path drop-ins | Fixed native before/after ordering in [PR831](https://github.com/mecattaf/dotfiles/pull/831). New/changed live path adoption remains an activation check. |
| Journal archive/dead-man absent | Contradictory import/role gates declare it on neither NAS nor coordinator; credential ownership also mismatches | Deferred NAS/journal repair; changing just one role check is insufficient. |
| Battery cap duplicated | Pinned asusd already restores the configured 60% threshold; a second unit writes it | Small cleanup after authorised hardware/AC-replug check. No battery change made. |
| Stale CA host selector | System trust still matches `strix`, unlike browser trust | First decide whether the retained private CA remains needed; align/retire together. |
| Bluetooth device discovery | Per-device subprocess loop duplicates BlueZ's native object snapshot | Candidate one-call API simplification; preserve paired-device policy. |
| Music acquisition preflight | Disabled capture still probes its host; legacy alias can select self-SSH in a manual compute invocation | Small conditional cleanup; alias and provenance are intentional. |
| Artifact file URL | Raw file:// concatenation misreads #/? in snapshot directories; actual Chrome fixture reproduced it | Fixed in [PR831](https://github.com/mecattaf/dotfiles/pull/831) with standard path-to-URI encoding; actual built wrapper passed spaces, #/?/%, Unicode and HTTP(S) controls. |
| Manual Brother text fallback | Default IP remains old subnet while the declared queue uses 10.42.0.4 | Deferred in issue 828; no printer/network test or print performed. |
| Generated font instructions | README still promises retired nightly update-center seeding | Documentation cleanup only; do not restore the retired mechanism. |

The custom offline rollback helper stays. Native nixos-rebuild-ng overlaps
with part of it, but still does two extra Nix lookups; its `--offline` is not
forwarded to those lookups. Intercepted absent-channel controls are not proof
of equivalent zero-evaluation/network behavior. Likewise, print receipts,
offline artifact assets, font provenance, recording failure retention, HDD
spindown and clean-core safeguards have real contracts; no generic purge is
justified by their existence.

The appendices record reviewed, intentional, conditional, excluded and deferred
areas. The Nix/service lane inventoried 128 declaration files; the CLI lane
inventoried 38 top-level executables plus supporting files. These counts are an
inventory, not a claim that every line or all hardware behavior was tested.
Agency implementation, Domicile switching and deeper NAS changes remain
separate. The call and Downloads lanes retain their deletion/verification safeguards.
Call upload failure leaves the local spool for explicit handoff retry;
Downloads deferral leaves source files for a later event or independently
verified external routine. Neither currently promises unattended reconnect
catch-up with no further event. Preserve these files while adding any future
native retry wiring. See [link/recording open seams](native-tools-review-2026-12-03/links-recording-open-seams.md).

See [CLI coverage](native-tools-review-2026-12-03/remaining-cli-audit.md),
[Nix/service coverage](native-tools-review-2026-12-03/remaining-nix-services-audit.md)
and [remaining data-tool coverage](native-tools-review-2026-12-03/remaining-data-tools-audit.md).

## GitHub identity correction

Wrong-account issue 827 was deleted; GitHub returned 410 with “This issue was
deleted”. Correct issue 828 and PRs 818/826/829/830/831/832/833 were verified as `mecattaf`.
No other `rawa-care` issue created that day or issue comment in this task's
checked time window remained in this repository. Shared runtime instructions
now require `gh api user --jq .login` to equal `mecattaf` before every write,
use authenticated gh, and verify resulting authors. The app connector is
read-only for Tom's repositories. This source rule is already active through
the NAS's raw instruction links; no fleet activation was needed.
