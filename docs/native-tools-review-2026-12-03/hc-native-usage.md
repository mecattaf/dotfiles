# Native hc usage audit — 3 December 2026

Read-only follow-up to the user's maximalist hc direction. Exact inspected
runtime/API is herdr-core 0.1.22, with the qualified PR826 native machine route.
No project CLI, agency implementation audit, Zenbook contact, real clipboard
access, live core call/restart, build or runtime experiment was performed.
Only source, existing receipts and ordinary local path metadata were read.

## The useful result

There is **one additional direct replacement candidate beyond image paste**:
`speak-clipboard` can use hc's existing remote exec + atomic file-write APIs
instead of opening two independent SSH connections. The next best native
opportunities are integration building blocks: stable terminal identity/cwd,
event subscriptions and optional small versioned documents. These should be
used when implementing recovery/host-aware opening, rather than inventing a
parallel terminal registry or repeated process scraping.

There is not evidence that every remaining SSH operation should become hc.
The exact native limits explain why bulk files, continuous audio, privileged
fleet operations and long compute jobs keep their selected transport. Using
hc fully includes choosing its persistent-terminal and short-exec primitives
for their different lifetimes.

## Ranked opportunities

| Priority | Actual seam | Intended native primitive | Recommended scope |
| --- | --- | --- | --- |
| 1 | Image helper's separate SSH/Python upload | `terminal.put` / `hc put` | Replace only the upload leg after size/lifetime/typing-under-upload qualification. Already found, now inspected through its native routing implementation. |
| 2 | `speak-clipboard` uses two SSH calls for a small text queue drop | `machine.exec` + `file.write` | Strong new small candidate. Keep NAS path ownership and the durable speech queue, use the existing client→NAS machine connection. |
| 3 | Future window/recovery and remote path integration can drift into title/PID/cwd scraping | `terminal.get`, terminal labels, `events.subscribe` | Use stable hc identities and authoritative foreground cwd/status; do not recreate or infer a terminal from a window title. Presentation remains Domicile's work. |
| 4 | New client views lack all of the NAS's retained output | `terminal.read` / `hc read` | Explicit opt-in retrieval complement to local Kitty scrollback. Preserve incompleteness/status flags; it is not a permanent transcript or command-history database. |
| 5 | A future small shared view manifest or status panel | `doc.get/set`, events, `server.status`, terminal/machine list | Native options already exist; do not build a new network KV service. Not an instruction to add a manifest or panel now. |

### 1. Image transfer uses the native routing scheduler already

The previous [image-gap report](../terminal-editor-followup-2026-12-03/native-image-paste-gap.md)
correctly records today's 32 MiB independent staging versus native put's
8 MiB total and terminal-owned cleanup lifetime. Client clipboard capture,
exact Kitty window/station rechecks and final bracketed paste remain needed.

One deeper finding: **a normal `terminal.put` addressed through the existing
direct NAS machine connection automatically gets upstream chunking** when the
peer advertises `put_chunks`. It does not need a hand-written chunk uploader.
The CLI reads the local file and calls `terminal.put`; the local core's remote
forwarder selects the piecewise protocol. On a multi-hop route whose terminal
still has another machine prefix, or an older peer, forwarding can fall back
to a whole call. [CLI entry](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/cli.rs#L477),
[native put forwarder](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/remote/put.rs#L32).

The scheduler starts each upload at 4 KiB, adapts up to 1 MiB per piece and
aims for roughly 350 ms of transfer time per piece. Only one acknowledged
piece occupies a link's bulk lane at once, with concurrent puts taking turns;
other traffic can cross between pieces. This is native fairness, **not a
measured zero-delay typing guarantee on slow Wi-Fi**. Bytes already queued in
a frame are not proven preemptible. A simultaneous echo/typing and upload test
is therefore important before claiming the native route is faster for every
interaction. Do not silently reduce the existing 32 MiB acceptance or assume
files survive terminal-record removal. [Piece limits/adaptation](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/put.rs#L80).

The root's subsequent private throttled-link probe now reproduces substantial
typing delay during native uploads; its final statistics are owned by the root
in `/tmp/dotfiles-next-pass-20261203/native-put-results.json`. This is a material
reason to avoid an unconditional switch, not merely a theoretical caveat.
That synthetic link is not a measurement of the actual Zenbook Wi-Fi.

#### Current master and an independent native API stream

Current upstream master was checked separately at commit
`81a2cb67c8bd6d3bb6cf777ce5eeab457aee8543` (3 December, 00:42:57 UTC).
It still hard-codes the 350 ms target, 4 KiB first piece and 1 MiB maximum.
The configuration structure exposes no piece-time/bulk-lane setting. It
keeps one framed connection per added machine; adding another name for the
same remote core is rejected as `already_added`. No documented independent
bulk association was found. This is a bounded source finding, not a claim
about every possible future upstream design. Source copies/hashes are in
`hc-master-source/manifest.json` beside this report.

One intended-protocol alternative can preserve native image ownership while
isolating bulk traffic: open an independent SSH `-T` connection to guarded
`hc-station connect` (or native `hc connect` after the existing clean-start
guard), then send a normal NAS-local `terminal.put` JSON-RPC call. That is a
second API connection to the same core, **not a second core or custom proxy**.
It bypasses the existing machine line's bulk frame queue and needs no remote
Python file-staging program. It still has native put's 8 MiB/lifetime limits,
and the local helper must correctly frame/read the request/reply and retain
the exact station/window check. It is not tested or proposed as ready here.
SSH's specific role would be an independent transport stream, not merely
authentication between machines already on Tailscale. Physical network queue
contention can still affect both streams; isolation is not a zero-latency
guarantee.

Sources: [master put constants](https://github.com/herdrdev/herdr-core/blob/81a2cb67c8bd6d3bb6cf777ce5eeab457aee8543/crates/herdr-core/src/put.rs),
[master configuration](https://github.com/herdrdev/herdr-core/blob/81a2cb67c8bd6d3bb6cf777ce5eeab457aee8543/crates/herdr-core/src/config.rs),
[duplicate-core guard in the pin](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/api.rs#L670).

`hc send` is not a replacement for the helper's final paste: it presses Enter.
The image helper deliberately inserts the path without submitting the prompt.
Native put itself types nothing. Preserve the existing client paste step.

### 2. New concrete candidate: `speak-clipboard`

The maintained [helper](https://github.com/mecattaf/dotfiles/blob/b238b6a4e5468c3df98d6c7314455c688c7d0b3d/home/dot_local/bin/speak-clipboard#L7)
reads client clipboard text, obtains `utility-path speech` through one SSH
call, then opens another SSH call to mkdir, write a hidden temporary Markdown
file and rename it into the NAS speech queue. This is a small control/text
operation, not an audio stream.

The native equivalent can be deliberately small:

1. `hc exec --on nas utility-path speech` asks the existing NAS owner for its
   storage root. Keep absolute-path/newline validation; do not hardcode the
   storage root or read and reinterpret private NAS configuration locally.
2. `hc file write --on nas <validated-root>/intake/<unique-name>.md` receives
   the text on stdin. The native implementation creates parent directories,
   writes a hidden neighboring file and renames it into place. The NAS queue
   continues to own rendering, quiet hours, playback and receipts.

This removes two separate connection setups and the remote shell quoting
pipeline. It adds no terminal, daemon, schedule or new queue. The client→NAS
association is already selected for the primary terminal route. This is a
source-backed simplification; no performance figure or successful real speech
delivery is claimed without qualification.

**The same typing-contention gate applies here.** Native `file.write` is one
inline base64 RPC, rather than put's adaptive chunks. Even a valid sub-1 MiB
article can occupy the shared machine line noticeably on poor Wi-Fi. A tiny
path lookup is a strong reuse of the existing line; moving an arbitrary text
payload onto it is conditional on latency-under-transfer measurements. The
independent native API stream described above is also an option for a queue
drop, potentially doing lookup and write in the same API connection. Native
file ownership/atomicity does not require sharing interactive transport bytes.

The relevant bounds are favorable but must be explicit. `file.write` accepts
8 MiB raw, while the actual speech queue ignores intake Markdown larger than
1 MiB. A clear 1 MiB input check would make that existing effective limit
visible rather than leave an oversized drop pending forever. UTF-8/whitespace,
exact trailing-newline behavior, name uniqueness, atomic watcher visibility,
file/parent permissions, symlink policy and duplicate/uncertain acknowledgements
need a focused fixture. `file.write` preserves an existing target's mode but
new files follow process umask; it follows target symlinks. It must not be
described as universally forcing mode0600. Its rename gives atomic visibility,
not a newly established power-failure durability guarantee.

Sources: [helper lines11–15](https://github.com/mecattaf/dotfiles/blob/b238b6a4e5468c3df98d6c7314455c688c7d0b3d/home/dot_local/bin/speak-clipboard#L11),
[queue's 1 MiB intake gate](https://github.com/mecattaf/dotfiles/blob/b238b6a4e5468c3df98d6c7314455c688c7d0b3d/pkgs/speech-session/queue.py#L36),
[native file write](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/files.rs#L152),
[native short exec](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/api.rs#L138).

### 3. Native facts for recovery and file identity

The selected launcher already uses native machine registration and
`terminal.run`, supplies `owner=tom`, `ui=kitty`, `seat=zenbook`, `kind=shell`,
and records the NAS-local terminal id in Kitty. This is good native usage.
Preserve that identity rather than use titles or foreground PID matches to
reconstruct it later. The same terminal is the recovery target; a lost UI is
not a reason to run another shell or harness.

`terminal.get` exposes live/finished state and foreground facts, including
`foreground.cwd`. That differs from launch `cwd`, which stays the initial
directory. A future remote-file/editor action can use the NAS terminal's
authoritative current directory and carry it as remote data instead of feeding
NAS OSC7 paths into a client-local `--cwd=current`. A native Nvim window outside
hc has its own identity and lifetime, so this does not put ordinary editing
back through hc.

`events.subscribe` offers a filtered snapshot followed by terminal fact changes,
heartbeats, and a `missed` indication plus fresh snapshot if the subscriber fell
behind. Its native label filters avoid an always-refreshing list loop. A
receiver should reconnect/resubscribe and accept the fresh authoritative
snapshot, not replay stale inferred changes. This is a terminal/document fact
stream; it is not a documented generic `machine.connected` event API.

The existing client→NAS association is not a free reverse remote-command
channel. An inbound peer may call back only send/get/read/wait on terminals;
`machine.exec`, file and doc operations addressed to that unconfigured peer
are refused. A future NAS→Zenbook desktop action therefore cannot assume
`hc exec --on client` works merely because the client has added NAS. It would
need a deliberately configured reverse machine association or retain the
existing specific desktop-command transport. Do not weaken that boundary
accidentally to remove a helper. [Native route permissions](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/remote.rs#L842).

These are appropriate primitives for the future recovery/view observer, not
an implemented Domicile mechanism in today's candidate. The separate recovery
lane must establish actual same-window reconnect behavior before selecting a
wrapper. Native `machine.connect` (`hc machine login nas`) already requests a
redial now; the machine supervisor already retries. Do not add a competing
network ping/restart loop without proving it fills a missing UI requirement.

Sources: [current launcher](https://github.com/mecattaf/dotfiles/blob/b238b6a4e5468c3df98d6c7314455c688c7d0b3d/home/dot_local/bin/domicile-terminal#L182),
[native facts/events table](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/api.rs#L90),
[subscription filters](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/api/types.rs#L445).

### 4. Native output retrieval complements local scrollback

The NAS retains hc history independently of the current Kitty window. The
fleet config gives each live terminal 32 MiB; attach repaint/history has its
own limits. `hc read --lines N nas/t7` can retrieve available NAS output when
it is absent from a freshly opened local Kitty. Keep ordinary local Nvim
Kitty scrollback for the selected fast local reading workflow.

This is not equivalent to terminal command history, a saved harness transcript,
or recovery of OSC133 command delimiters from a visual repaint. For full-screen
TUIs, native reading can involve a guarded scroll/stitch operation. When the
program reports working/blocked/error it returns only the screen and marks
history incomplete rather than scrolling it. Honor that result; do not turn
this into an unattended aggressive read loop during a user's task.

Source: [exact read implementation](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/api.rs#L394).

### 5. Optional native shared documents and observation

If later view restoration actually needs a small durable mapping beyond
terminal labels, hc already has `doc.get`/`doc.set`: opaque JSON up to 1 MiB,
version comparison, atomic persistence and document change events. That is a
native option for a tiny manifest, not a clipboard archive, binary file sync,
general multi-device merge engine or reason to add another server. Prefer
deriving view identity from native terminal facts first.

The maintained fleet observer deliberately retired its Herdr v1 attention
panel. Its old `c_attention` body remains in source but no host gets the
`attention` role; the function returns missing-by-design before calling the old
`herdr` commands. **That is not a currently broken hc collector.** If the user
later wants a native hc status panel, use `server.status`, terminal/machine
facts and events rather than reviving old `herdr agent/pane` scraping. That
panel remains separate product work, not an agency audit in this pass.

Sources: [doc implementation](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/api/doc.rs),
[intentional observer role retirement](https://github.com/mecattaf/dotfiles/blob/b238b6a4e5468c3df98d6c7314455c688c7d0b3d/modules/fleet-status.nix#L22),
[early-return gate](https://github.com/mecattaf/dotfiles/blob/b238b6a4e5468c3df98d6c7314455c688c7d0b3d/pkgs/fleet-status/fleet_status.py#L712).

## Native limits: where SSH/rsync remain appropriate

| Operation | Exact native constraint | Current conclusion |
| --- | --- | --- |
| A short bounded remote command | `machine.exec`: default 60 s, maximum 600 s; stdin/stdout 8 MiB, stderr 1 MiB; caller disappearance ends its work | Good for lookup/check commands. Wrong lifetime for Claude/Codex sessions or a remote editor intended to survive disconnects. |
| A durable interactive TUI/job | `terminal.run` plus attach/wait/events, independent parent policy | The intended hc persistence mechanism. `keep` replaces a lost program with a shell; it never restarts the previous harness task. |
| File write/edit | Atomic path replacement, up to 8 MiB raw per write; follows symlink; whole-file semantics | Good for bounded text/metadata drops. Not a resumable directory transfer. |
| File read | UTF-8 lines, bounded output; binary can use bounded `exec cat` | Do not imply hc cannot retrieve any binary. Both paths remain bounded and lack rsync semantics. |
| Clipboard history replica | Histories may exceed 8 MiB; needs consistent snapshot, retry and retention contract | Native file.write alone is not a complete synchronization service. |
| Recording/Downloads files | Large files/directories, resume, metadata and explicit retention | Keep the established bulk transfer. Optional tiny lookup/control calls can be considered separately. |
| Speech PCM/audio playback | Continuous binary pipe and up to 1800 s ownership/receipt timeout | Existing dedicated streaming path is not a drop-in machine.exec workload. |
| Print renderer | Up to 64 MiB PDF and 1800 s render deadline | Exceeds native exec's output/time limits; keep the bounded selected compute exchange. |
| Heavy compute/fleet activation/privileged recovery | Explicit fleet-exec/Nix SSH-builder and privilege policies | Do not route these through a new hc core merely to remove the word SSH. Existing user instructions apply. |

Native exec's subprocess sweep is a reason to avoid treating it as generic
fire-and-forget background launching. Native `run` has a different lifetime:
even a foreground run's wait timeout can return while the program continues;
keep its returned address instead of launching a duplicate. Likewise, an
unknown outcome after native write/put finish is not a safe automatic retry
without checking for the prior result.

## Existing adapters that are justified, not duplication findings

- `hc-station` and the one-shot systemd clean-start guard call the native
  protocol while preventing accidental core environment contamination. The
  ordinary native CLI generally autostarts when the socket is gone; there is
  no general exposed `--no-autostart` switch in this pin. Replacing the guard
  with bare CLI calls would remove an existing protection. The thin raw-RPC
  adapter is not another network transport or per-byte forwarder.
- `hc-restart-clean` invokes upstream `server restart --fresh`, with the Nix
  executable and environment boundary. Replacing it with a persistent service
  that supervises `serve` would compete with hc's own holder supervision.
- The old unmanaged `~/bin/hc` installation is already retired: read-only local
  PATH inspection now resolves both hc/herdr-core to the Nix profile, with no
  `~/bin/hc` or `~/.local/bin/hc` file. Do not rediscover its historical comment
  as proof that an old binary still shadows the fleet today.
- Native hc templates, send/wait/delivery semantics are already available, but
  the agency's current implementation is explicitly excluded from this audit.
  No claim is made that those integrations have been reviewed here.
- Nvim's selected ordinary remote transport remains native Nvim + Kitten SSH;
  hc file or image features are not a reason to reroute it through hc.

Primary upstream contract: [versioned hc manual](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/SKILL.md).
The manual/API and local 0.1.22 source were cross-checked. The explicitly labeled
master check above does not attribute new features to the pin, and this pass
selected no update.

## Recommended sequence

First qualify native image put under concurrent terminal traffic and explicit
size/lifetime requirements. Next qualify the small speak-clipboard native
exec/file-write replacement, including article-sized text latency and whether
its file write needs an independent API stream, preserving the speech queue.
Use the native facts/event primitives when the recovery lane proves what the
current attachment UI actually does. Keep any shared-document manifest or
new status panel optional until the desktop's concrete ownership need exists.
No new sync engine, restart manager or broad SSH purge is justified by this
audit.
