# Links, local scrollback and recording delivery — remaining seams

3 December 2026. Bounded read-only completeness pass over the current combined
source, prior hyperlink evidence and cached exact Kitty 0.50 / scrollback 9.2.1
source. No live data, client, network, printer, clipboard, browser or service
test. No implementation or GitHub write. This report is the only file written.

## NAS HTML: the native pieces exist, the fleet workflow is not connected

The requested path is **NAS HTML plus its assets → private HTTP(S) URL → local
Domicile browser**. Native Tailscale Serve already supports static files and
directories; an existing backend can instead use native Serve proxying. No
custom static server or copy of each file to the laptop is required.

The concrete missing contract is ownership of a selected export/snapshot mount,
its URL and the client-local browser dispatch. Retired private Caddy hosting
does not imply Serve has no persisted mounts. Previous read-only Serve status
found static mounts plus an existing root proxy; those are not a clean generic
preview declaration. Preserve them, do not reset Serve, and choose a preview
origin separately from the existing app. An extra path under the same origin
does not isolate active HTML from that app.

Current opening policy still selects **Chrome**:

- `home/dot_local/bin/desktop-web:8` returns `google-chrome-stable --new-tab`.
- `home/dot_local/bin/desktop-open:13` routes HTTP(S) to that helper.
- `modules/domicile-apps.nix:14` sets BROWSER and HTTP/HTTPS/HTML MIME defaults.
- Bare PATH `domicile open TARGET` is redirected by
  `home/dot_local/bin/domicile-route:8`. A similar exact-form wrapper exists
  inside the physical-session package.

The built candidate's absolute `/run/current-system/sw/bin/domicile` is the
upstream native launcher, so an explicit local native browser helper can use
`/run/current-system/sw/bin/domicile open https://...` in the desktop session.
There is no exported system `domicile-real` command. Native `open --app URL`
also bypasses the simple wrapper but deliberately creates an app-style window.
The desired default/presentation needs its separate Domicile pass and an actual
browser test; adding an HTML database/URI alone does not select Domicile.

Keep the asset directory and correct trailing-slash/base URL. A single remote
HTML download does not preserve relative assets, and a prefixed static mount
does not rewrite `/assets/...` or implement SPA backend/deep-link behavior.
Offline HTML access is a separate caching/copy requirement.

## Kitty remote-file links are not web previews

Exact Kitty 0.50 `Window.open_url()` intercepts an OSC8 foreign-authority
`file://nas/path` hyperlink before ordinary open-actions. It attempts the SSH
remote-file kitten, which needs SSH connection metadata. Native `hc attach`
is the local foreground program and does not provide that metadata; the
existing branch reports “No SSH connection data found.” An open-actions rule
alone therefore cannot fix every remote-file click. Plain detected text URLs
and actual OSC8 hyperlinks can take different routes.

For **HTML**, emit/click the real HTTP(S) preview URL; that reaches the normal
local opener without file-download handling. For NAS text/code paths, a
host-aware native-editor route remains missing. Do not strip the remote
authority and assume `/home/tom/...` is local merely because both hosts have
that path. Links inside the native Nvim UI and inside local scrollback also
need their own acceptance test; their hidden/absent foreground SSH context is
not proof that Kitty has usable remote-file metadata.

A local click can invoke a local browser/editor command. This does not require
assuming hc's existing client→NAS association grants arbitrary NAS→client exec;
that reverse operation is not part of its established contract.

## Local scrollback remains a sensible independent route

The seat-generated `kitty-scrollback-nix.conf` points at the installed local
plugin; Kitty's full, last-command and clicked-command bindings remain.
Plugin 9.2.1 finds **local nvim**, sets `KITTY_SCROLLBACK_NVIM=true`, uses a local
overlay and obtains local Kitty text. It does not invoke NAS `vi` or hc. The
new remote clipboard guard explicitly exempts this local viewer.

Two distinct limits remain:

1. The prior private byte/parser proof established that fresh Fish OSC133
   command markers pass through hc. Reattach paint restores text and OSC7 cwd,
   but not historical OSC133 command boundaries. In that fixture the
   last-command view included the repainted prompt/command text; a subsequent
   live command restored precise selection. Full visible history and semantic
   last-command history are different guarantees.
2. No host-aware hyperlink opener is configured in local Nvim. A `gx`/local
   opener must not be advertised as NAS-file routing. Generic Kitty
   `--cwd=current` can also interpret remote OSC7 cwd as local when foreground
   hc looks local. The selected native editor already avoids this by passing
   `--cwd=~` locally and carrying NAS cwd as remote request data.

Do not replace local scrollback with remote editing to solve these narrower
link/metadata seams.

## Call recordings and Downloads are separate pipelines

**Yes: call staging starts when a local recording is stopped/finalized.**
`call-record` closes the two recorders, builds `mix.wav`, then hands the closed
directory to NAS using tar/SSH. It resolves NAS's configured recordings root,
checks every source file with SHA256 on NAS, and removes the client spool only
after successful transfer and verification. Failed upload/verification keeps
the spool and supplies explicit `call-record handoff DIR` recovery. A failed
diarization launch leaves the verified NAS recording safe and reports the
NAS-side retry separately. The handoff does not resume a partial tar transfer;
an offline/reconnect retry is manual, not an installed retry service.

NAS then sends GPU work to Strix via `call-diarize-remote` and mandatory
`fleet-exec`. It uses a fresh UUID compute directory, keeps durable originals
on NAS, and retains compute scratch if processing, return or transcript
publication fails. Scratch cleanup is after successful output return and
publication. The final publisher checks completed GPU provenance, source
stability, private files and an atomic/fsynced content-addressed publication.
Those guarantees justify the staging; do not remove the client SHA256 deletion
gate as a generic “duplicate checksum” cleanup.

The smaller optimization lead is only `rsync --checksum` on the **outbound
NAS→fresh-empty-compute-directory** copy. No existing destination needs its
pretransfer checksum comparison; rsync's transfer integrity is separate. The
earlier 128 MiB warm fixture measured about 11 ms extra source hashing. This
is not a cause of typing lag and is not changed here. The return/retention
contracts must remain when making that later isolated simplification.

**Downloads** instead uses an event-triggered NAS pull from the client:
completed-file exclusions, protected arguments, safe links, resumable partials,
atomic final replacement, overwritten-version backups and per-run receipts.
It uses no `--delete`, `--inplace` or source deletion. NAS-only files and client
source files survive. Both ends parse their own XDG download path as data.
The helper pins Python/SSH/rsync and peer profile commands; watcher drop-ins
are prepared before Home Manager reloads systemd.

Its remaining delivery boundary is explicit: an offline notification returns
a recorded deferral; the source files remain, and a later directory event or
an independently functioning external routine invokes another pull. Dotfiles
has **no reconnect/startup retry clock** for this helper. The documentation's
Substrate routine is not proof that such recurrence currently executes; this
lane did not inspect agency runtime. Existing tests cover ordinary background
completion, retained partials and a later retry, not automatic offline catch-up
with no later event or the last worker-exit event race. Do not reuse this
event-only behavior as the clipboard's stronger delivery guarantee.

## Evidence pointers

- `docs/terminal-editor-followup-2026-12-03.md`, HTML/remote-path and transfer sections.
- `docs/terminal-editor-followup-2026-12-03/hyperlink-review.md`: exact native source, prior Serve status, command-marker byte/parser receipts and official references.
- `home/dot_config/kitty/kitty.conf:114`, `home/home.nix:145`, `home/dot_config/nvim/lua/options.lua:21`.
- Cached Kitty 0.50 source: `/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/window.py:1519`.
- Cached scrollback 9.2.1 source: `/nix/store/yxgr7dvddv42a88m1cc6nc1hz7gbq04j-vimplugin-kitty-scrollback.nvim-9.2.1/python/kitty_scrollback_nvim.py:151`.
- `home/dot_local/bin/call-record:115`, `home/dot_local/bin/call-record:228`, `home/dot_local/bin/call-diarize-remote:9`, `home/dot_local/bin/recording-transcript-stage:45`.
- `home/downloads-mirror.nix`, `pkgs/downloads-mirror/downloads-mirror.py:119`, `tests/downloads-mirror/test_downloads_mirror.py:100`, `docs/downloads-mirror.md`.
- `/tmp/dotfiles-efficiency-audit-20261203/AUDIT.md`: original checksum finding and bounded synthetic measurement.

Repository paths above are relative to the reviewed dotfiles source. Prior
receipts establish only their stated scope; this pass did not rerun them or
claim live transport, recurrence, browser behavior or physical seat success.
