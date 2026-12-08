# Terminal and editor follow-up, 3 December 2026

Tom's current choices supersede the earlier audit's alternatives:

The [next review](native-tools-review-2026-12-03.md) supersedes this pass's
tentative cliphist proposal with tested Clipvault/SQLite components, native
reconnect details and the current open-seam list for the planned update.

- Use Herdr Core's native machine route, with Kitty as the terminal. SSH
  carries the supported non-PTY connection; no new network bridge is selected.
- Ordinary fish supplies the prompt and command history. Keep the blue full
  path, leading blank line and orange arrow. Atuin and Starship are retired.
  The archived Atuin export and existing data are not deleted.
- Neovim runs on both NixOS ends. The ordinary editor is native remote Nvim
  in its own local Kitty view, with Kitten SSH as the preferred entrypoint.
  Local Nvim for Kitty scrollback remains. Broad plugin cleanup is deferred.
- Preserve unsaved NAS buffers over connection loss. Input that never reaches
  the server is a separate offline-editing question, not a persistence promise.
- Warm view switching belongs to Domicile, including the TUI/chat pairing.
  Hidden native Kitty tabs are not the chosen integration.
- Native Claude/Codex external editors have their own process-completion
  contract. The async ordinary `vi` launcher is not a suitable drop-in
  `VISUAL` until that contract is deliberately handled. An editor inside hc
  may be an explicit exception for this use.
- The new clipboard target is durable local capture on Zenbook plus eventual
  NAS history replication. It must keep working offline and preserve history
  across reboots, without a heavy polling client. This supersedes October's
  client-only/no-sharing proposal. The later review selects source-built Clipvault with native SQLite replication;
  packaging/component proof is not an installed capture/picker service.
- HTML on NAS should open in the Domicile browser on Zenbook through an
  appropriate private URL. Hyperlinks, local scrollback and remote file
  identity require dedicated integration checks.

## This configuration change

Fish now provides the prompt without subprocess-backed SSH labels. Its native
status formatter shows a failed final command or pipeline status; like stock
fish, it suppresses a lone SIGPIPE and a pipeline that finishes successfully.
Existing shell aliases, fish history and editor diagnostics remain separate.
The earlier audit could not identify the remembered “X errors found” display:
the actual Starship format never rendered its status module. No diagnostic
plugin or system failure reporter is removed by this change.

Atuin's client, sync server, firewall rules and key delivery are removed.
The inactive ciphertext remains for recovery. The Strix home keep-list
deliberately retains old Atuin data so tool retirement cannot silently turn
into history deletion at the next boot. No new history service replaces it.

Huion's implementation and package source remain, gated by
`myHuion.enable`, which defaults false. The default profile installs no Huion
capture/upload services, udev trigger or Huion-specific BlueZ patch. Existing
spooled pages are not deleted. Re-enabling requires a later qualification.

No fleet activation is part of this source change. Source on NAS uses raw
links, so merging into its canonical checkout and adopting the declarations
must be coordinated with existing shell sessions. The current research
artifacts are under `/tmp/dotfiles-followup-20261203` on NAS. The durable
research and selected synthetic receipts are archived alongside this document.

## Qualified behavior and recommended next steps

### Native terminal route

[PR826](https://github.com/mecattaf/dotfiles/pull/826) keeps hc's upstream
machine association, relay, reconnect and attachment protocol. Its default
machine route uses SSH without a remote PTY; hc owns that connection. Tailscale
provides reachability but does not expose hc's Unix socket by itself. There is
no additional outer interactive SSH session running a second attach client.
The small fleet `--via` helper replaces itself with SSH; it does not forward
individual bytes through Python. It adds the separately documented clean-core
start guard and SSH policy, not another transport protocol.

The candidate's exact-launcher private test measured 100 printable-byte samples
after 20 warmups: median 2.768 ms, p95 3.546 ms. The earlier outer-SSH comparison
was about 20–21 ms. These are isolated Strix transport measurements, excluding
physical keys, Kitty rasterization, Intel display scheduling and Zenbook WLAN.
Ethernet on Strix should beat Zenbook Wi-Fi/Tailscale; these figures do not
predict the laptop's absolute latency. The candidate still needs a supervised
Zenbook adoption before assigning all observed regression to this one change.
The smooth local Kitty observation continues to weigh against a general
Domicile typing stall, without ruling out compositor/network interactions.

The earlier network audit is more specific than “Wi-Fi is slower.” Direct-LAN
and Tailnet byte echoes both showed about 63 ms p95 and 91 ms maximum, with
roughly 90 ms stalls also visible toward the access point, NAS and Strix. NAS
status reported an active direct Tailscale endpoint; its `Relay=par` field is
the home DERP region, not proof this traffic was relayed. This supports a
common WLAN-path contribution rather than a demonstrated Tailscale detour.

Crucially, the measured interactive OpenSSH 20 ms packet cadence, its binary
and effective configuration were unchanged across the refresh. Removing that
component is a proven optimization, not a causal explanation for why the
regression began yesterday. That timing question remains unproven without the
authorized field comparison. No privacy setting was globally disabled.
See the archived prior [transport isolation](terminal-editor-followup-2026-12-03/prior-transport-isolation.txt)
and [SSH/network audit](terminal-editor-followup-2026-12-03/prior-ssh-network-audit.txt).
The earlier controlled [old/new Domicile comparison](terminal-editor-followup-2026-12-03/prior-domicile-typing-comparison.txt)
also did not reproduce a general 50–200 ms delay on AMD. It found about 2 ms
more local receipt overhead in newer checked builds, with source/build flavor
confounded. Those runs measured acknowledgements before repaint, and their
instrumentation's SSH forwarding channel disabled interactive packet pacing.
They neither measure physical Intel/Wi-Fi latency nor reproduce the old custom
Imagine shell against today's actual shell. They narrow causes without
establishing which change triggered the Zenbook regression.

### Native fish is sufficient

The selected success prompt is exactly a leading blank line, full blue cwd
(`~` at home), then orange `❯ `. Starship is unnecessary for that appearance.
The actual checked-in native function rendered in 0.245 ms per prompt in the
Strix resident-shell component test. The exact currently installed NAS fish
4.7.1 also passed the same semantic checks on Strix (0.241 ms component median).
This is prompt rendering, not keystroke
echo latency; it does not explain continuous typing delays between prompts.
Success, nonzero exit, interrupt, pipelines, spaces/Unicode directories and
unchanged output under SSH environment markers were checked. Existing fish
sessions can retain loaded Starship functions until replaced by a fresh shell;
no live shell was forcibly reinitialized.

### Remote Neovim survives UI disconnection

Real Kitten 0.50, OpenSSH and the exact native Nvim 0.13 pin passed private Strix
tests. Both named unsaved edits and an unnamed draft retained the same remote
editor PID after network reset, a fresh client runtime, local UI SIGKILL and
reconnect. The original source file remained unwritten. Text already rendered
inside the editing buffer has reached the remote editor. While a gated link
was stalled, the raw terminal had echo disabled and emitted zero new bytes;
in these tests, unseen keys arrived when the same TCP connection resumed and
were discarded on reset. This is
preservation of visible work, not an offline editor.

Native swap recovered named and unnamed dirty buffers after 650 ms idle followed
by a forced editor death, without a manual save/preserve. Keep swap on persistent
NAS storage; an actual server crash can still lose edits after its last swap
update. Undo files are a separate feature and do not replace unsaved swap.
Kitten's `-T` passthrough is compatible; this does not imply its interactive
SSH bootstrap runs on this RPC connection. Selecting Kitten currently uses the
pin's internal `vim.net._ssh.ssh_cmd` hook, guarded by the adapter; requalify it
when updating Nvim rather than treating it as a stable public setting.

[PR818](https://github.com/mecattaf/dotfiles/pull/818) holds the native
editor route and now opens a separate held Kitty OS window for Domicile to
switch shell/editor independently. See the later review for final source
and dependency qualification. Local
Kitty-scrollback Nvim stays local. Broad plugin cleanup remains deferred;
native 0.13 autoread watchers are a concrete candidate to replace much of the
custom directory watcher, with delete/recreate fallback retained deliberately.

See [disconnect qualification](terminal-editor-followup-2026-12-03/nvim-disconnect.md)
and [synthetic receipts](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/terminal-editor-followup-2026-12-03/receipts).

### Harness editing and warm views have different lifetimes

The original July 15 history confirms both the Claude blank/frozen view and
attachment loss in a custom composer. Current Claude still uses synchronous
external-editor waiting; Codex also waits for editor completion before reading
its temporary prompt file. The asynchronous ordinary native `vi` launcher is
therefore unsuitable as an unconditional EDITOR/VISUAL replacement. Native
Nvim 0.13 has no implemented `--remote-wait` flag to solve that transaction.

The simple scoped exception is `EDITOR=nvim` inside hc for native Ctrl+G
prompt editing, preserving the harness's attachment import. Finish/cancel is
explicit; disconnect or view detach must not count as a successful save.
Claude's native “Show last response in external editor” now supplies the old
commented-context feature. It is a preference in `~/.claude.json`, ignored in
`settings.json`, and includes at most the last 50 lines. The preference is off
by default; no preference was changed.
Native `/export filename` also avoids recreating the former second-Claude
snapshot viewer for deliberate conversation reading.

Domicile has native grouping, tabbed layout, focus and hide primitives. Keep
the distinct Kitty OS views warm, with stable context identity and geometry;
do not confuse hiding a UI with ending its NAS process. Switching views cannot
make a synchronously waiting Claude TUI independently interactive. Browser
discard can lose typed text, so a warm chat companion needs deliberate draft
ownership. No Domicile binding or agency implementation changed in this pass.

See [history and handoff contracts](terminal-editor-followup-2026-12-03/editor-handoff.md).

### Clipboard: persist locally, replicate independently

Cliphist is useful for local durable history, but it does not implement network
replication. Current released 0.7 silently discards inputs larger than 5,000,000
bytes after reading them; newer master capabilities must not be attributed to
that release. Synthetic text, PNG, 4 MiB binary, dedupe, a three-entry item
limit and sensitive-state skipping passed. An 8 MiB input was silently omitted.
Unchanged 0.7 therefore does not meet the full image-history contract; Domicile
currently permits images up to 32 MiB in its memory history.

The least-glue candidate is local event-driven capture plus a bounded,
consistent published snapshot, followed by standard independent one-way file
delivery to NAS. Never synchronize the live bbolt database or keep its lock
while waiting for the network. A read-locked 8 MiB snapshot took 3.7 ms on Strix;
a 150 ms lock delayed a new store to 160 ms, and a 1.25 s lock made a new store
fail with the tool's 1 s timeout. Large-history contention remains a deployment gate.
Pending delivery must survive reboot and retry after reconnect without another
copy event. A bounded rolling replica is not a permanent archive of every copy:
1,000 offline copies with a 750-entry cap can lose 250 before upload. A complete
archive would need protected unsent state and deliberate NAS retention. Browsing
older NAS history and restoring it to the client is also distinct from backup.

hc's general atomic `file.write` accepts 8 MiB raw, but does not supply resumable
binary archive replication. Its chunked `terminal.put` files have terminal
lifetime and are unsuitable history ownership. Do not couple backups to a
live terminal just to reuse hc. Existing file-per-entry clipdir is promising
but currently needs atomic publication and stable picker IDs before adoption.
No clipboard manager, syncing service or live selection was changed.

A separate native-tool opportunity remains in terminal image paste. The current
`hc-paste-image` helper uploads every image through a separate SSH/Python stage,
although hc's `terminal.put` is explicitly designed for pasted images. That
native terminal lifetime is appropriate here, unlike clipboard-history backup.
The current helper accepts 32 MiB and retains staging beyond terminal removal;
native put accepts 8 MiB total and deletes its files with the terminal record.
Keep the local clipboard/window-identity/bracketed-paste work, but evaluate
replacing only the upload leg after resolving those size/lifetime differences.
This remains unimplemented; neither real image UI nor transfer contention is
qualified by the earlier route-metadata test. See the [native image-paste audit](terminal-editor-followup-2026-12-03/native-image-paste-gap.md).

Nvim's native clipboard route is independent of hc: remote provider → local
Nvim terminal UI → Kitty → client Wayland clipboard. Actual native `yy` and
`dd` emitted exact OSC52 writes in the private client terminal. The candidate
uses `unnamedplus` and recognizes `NVIM_APPNAME=nvim-remote`; no hc environment
marker is needed. Client compositor/history acceptance still needs a seat check.

With the existing copy-only provider, Nvim `p` uses that editor's server-side
copy cache. Use Kitty's user paste (normally Ctrl+Shift+V) for the current client
selection, including restored history. A real native bracketed-paste probe
passed without clipboard-read queries. A separate synthetic reply also proved
native Nvim can carry OSC52 reads; transport no longer prevents them. Enabling
the bundled read provider would still introduce Kitty read-ask UX and its
timeout behavior. Kitty's newer MIME/permission protocol does not automatically
upgrade Nvim's OSC52 provider or synchronize history. Replication must not
overwrite the active clipboard selection.

See [clipboard tools, release limits and measurements](terminal-editor-followup-2026-12-03/clipboard-offline-sync.md).
The separate [native Nvim clipboard proof](terminal-editor-followup-2026-12-03/nvim-native-clipboard.md)
records copy, delete, cached put, client paste and synthetic read semantics.

### HTML and remote paths

For NAS HTML, keep a selected HTML+assets snapshot on NAS, expose an actual
private URL through native Tailscale Serve, and open it through the intentional
native Domicile browser route on the seat. No custom static HTTP server is
needed. NAS already has persisted Serve static routes; that does not make them
a clean fleet-owned generic preview mechanism. Preserve existing routes and
choose a preview origin deliberately rather than sharing the current app's
origin by adding another path. Relative assets need the right directory/base
URL; a remote `file://` link is not a web publication mechanism.

The home PATH wrapper redirects bare `domicile open URL` to Chrome. A second
wrapper exists inside the physical-session launcher package, with a sibling
`domicile-real`, but that package is not exported as the system CLI. Inspection
of the built client closure confirms `/run/current-system/sw/bin/domicile` is
the upstream native launcher and `sw/bin/domicile-real` does not exist. Use the
verified absolute native launcher (or its Nix-pinned path) for an explicit native
browser helper. Do not rely on an unqualified `domicile-real` name. Native
`open --app URL` also bypasses the home wrapper, with different app-window
presentation. The browser flow itself still needs isolated desktop qualification.

Kitty intercepts foreign-host OSC8 `file://` hyperlinks before open-actions and
tries to discover a foreground SSH process. Native hc is the foreground
process, so an open-actions rule alone does not solve all NAS file clicks.
Retain host identity; never silently treat an NAS path as a client-local one.
HTTP preview URLs use the normal opener path. Automatic native editor links
and links inside local Nvim scrollback still need end-to-end qualification.
Full scrollback remains a local viewer.

An isolated raw-byte test with hc 0.1.22 and both NAS fish 4.7.1 and Strix fish
4.8.1 confirmed that fresh OSC133 command markers pass through hc without
SSH-kitten shell injection. Reattachment repaint retains OSC7 cwd and old text
but emits no historical OSC133 command markers. Feeding those bytes to the
actual Kitty 0.50 screen parser made last-command output fall back to the
entire repainted screen; the next live command again produced only its output.
This qualifies that fixture, not every retained-window reconnect. It explains
why full scrollback and last-command history cannot be promised interchangeably.

There is a separate cwd seam: generic Kitty `--cwd=current` can trust a remote
OSC7 path while treating foreground hc as local. The scrollback plugin itself
uses the local child's cwd; future host-aware file launchers must not reuse a
NAS path as a client directory accidentally.

See [hyperlink and browser review](terminal-editor-followup-2026-12-03/hyperlink-review.md).

### Transfers and deferred NAS work

Call recording and Downloads are separate pipelines. Client call finalization
sends its closed directory to NAS with tar/SSH, verifies every file by SHA256,
and retains the local spool on handoff failure. The later NAS→Strix diarizer
hop uses rsync with checksum into a fresh UUID directory; that is the small
redundant source-hashing lead from the first audit. Downloads uses its own
event-triggered NAS pull with safe partials and overwritten-version backups,
without checksum, delete or inplace. Neither pipeline was changed here.
The candidate downloads-mirror check passed.

Huion's two client units were already inactive. Nix's unit tree is read-only,
so ordinary force-mask failed without changing it. A targeted runtime drop-in
now gives both units the always-false `ConditionPathExists=!/`; they cannot
start in this boot. No Bluetooth restart occurred. This temporary override
expires at reboot; the tested declarative gate supplies the durable off state
when this branch is normally activated. Implementation and spool remain.

[Issue 828](https://github.com/mecattaf/dotfiles/issues/828) records the explicitly
deferred NAS discovery/service pass. The remaining nmbd listener is a small
policy mismatch, not evidence for the typing slowdown. No unrelated NAS
service was stopped. Initial duplicate 827 was created through the wrong
`rawa-care` connector identity. It has now been deleted (GitHub HTTP410), not
merely closed. The replacement issue828 and PRs818/826/829 were verified as
`mecattaf`. Shared agent rules now require verified `gh` identity before every
GitHub write; the connector is read-only for Tom's repositories.

## Validation and adoption boundary

The implementation at 42dc12f7 passed Nix formatting/diff checks, full flake
evaluation and these realised Strix checks: nas-agent-host, fleet-roles,
closet-topology and downloads-mirror. The complete client output is
`/nix/store/05x0wphvknfh8cyhpmhkjkxmajyi8fhl-nixos-system-client-26.11.20260723.e2587ca`.
An independent source review found no blocking regression. Synthetic prompt
receipts qualify the actual new function on both fish versions; clipboard and native Nvim runtime
experiments used target-side runtime-test. No full fleet activation, Zenbook
transport change, live editor/core restart or forced shell reinitialization
was performed. Apart from explicitly requested Huion administration, the client
was left out of the experiments.

The final integration check also built a separately preserved combined source
candidate from PR829, PR826 and PR818. It exposed four old/new transport
conflicts and obsolete outer-SSH tests; the resolution retains PR826's native
transport and its complete test suite. The combined full client system and
hc-station, nas-agent-host and fleet-roles checks now pass on Strix. See the
[combined qualification](terminal-editor-followup-2026-12-03/combined-native-qualification.md)
and its exact source branch/JSON receipt. This does not merge any feature PR
or qualify the managed desktop interaction. The old editor overlay still needs
the selected separate OS-window presentation. In particular, adopt the qualified
NAS `hc-station connect` helper before changing the seat launcher that calls it.
Keep the original transport PR's live-core adoption safeguards intact.

Other first-pass leads remain deferred: fish's upstream foreign-env/Babelfish
choice needs environment-parity checks; Nvim's unconditional synchronous Git
ignore callback and custom watcher need the later plugin pass. Existing NAS
media cold-start gates, NFS/reachability guards, Wi-Fi fallback logic, print
receipts and persistent model loans have concrete purposes and were not
removed merely because they contain waits or background services.
