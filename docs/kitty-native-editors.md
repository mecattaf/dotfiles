# Native Kitty editors and the Neovim remote-SSH opening

## Native fleet direction, updated 3 December 2026

The old Agency Kitty/dsh-editor implementation below is historical. Fish `vi`
now starts a local Nvim 0.13 UI and uses native `:connect ssh://nas`; editor
logic, files and unsaved buffers remain on the NAS, outside hc. From a NAS
shell, Fish calls `$HOME/.local/bin/nvim-remote` directly. Herdr starts
non-login Fish with a service PATH that can omit this directory. The launcher
uses Kitty's native `launch --type=os-window --os-window-class=domicile-editor`
to open that UI and returns after Kitty acknowledges the launch, like gvim. The distinct
app ID keeps Imagine from counting the editor as another NAS terminal with the
same Kitty PID. The origin selector remains `--source-window=state:self`.
The editor uses `kitten run-shell --shell=fish` for the local prompt after exit.
Kitty's `--hold` would inherit the NAS launcher configured by `domicile-apps`
and create another NAS station.

The launcher keeps the terminal and editor independent even when Kitty shares
one process between the two Wayland windows. In a private `runtime-test`
namespace with an empty disposable Domicile desktop, use
`tests/native-nvim/kitty_window.py --domicile --kitty /path/to/kitty --hc /path/to/hc`
to check both application IDs, launch acknowledgement and viewer loss.
The separate `native_ssh.py` test exercises Neovim through a local SSH fixture.

Ordinary seat-side `vi` uses the same launch; only the internal `--ui` entry
runs Nvim in that new terminal. The original shell stays ready independently.
The NAS terminal must permit Kitty remote control; only the NAS window launcher
opts in. No editor daemon, callback service, holder or `EDITOR` override is
introduced.

The small `native_remote.lua` adapter carries cwd/files through public RPC,
which the SSH URI itself does not support, and finds a marked same-directory
server using `serverlist({peer=true})`. Existing local native tunnels are
reused; after a lost tunnel, a new native SSH opening uses the remote
`:connect` command to relink to the retained server. Neovim owns persistence,
SSH forwarding, discovery and tunnel cleanup. `:detach` leaves the NAS editor
running and returns this UI's held window to local fish; `:qall` ends the NAS
editor and also returns to local fish. Plain `nvim` remains available for ordinary
local editing and startup flags. `vi` accepts files, `+command` and `-c command`.

The SSH entrypoint is `kitten ssh`, selected through the pinned Nvim 8cf5599
`vim.net._ssh.ssh_cmd` command vector. This is a small internal extension point,
guarded against a changed type or unexpected command; an upstream pin update
must rerun the native lifecycle test. Nvim's calls use `-T` or `-G`, so Kitty
uses its noninteractive SSH passthrough. The explicit version preflight also
uses `kitten ssh -T`. Nvim still owns the RPC protocol, remote bootstrap,
config copy and retained server; no global SSH alias or second SSH framework
is installed. This entrypoint does not add offline editing or network roaming.

Native SSH overwrites only its reserved `~/.config/nvim-remote/`. Its copied
init delegates to the NAS's canonical `~/.config/nvim/`, so client Nix plugin
paths never replace NAS plugin paths. The launcher checks the remote non-login
PATH for a sufficiently new Nvim before connecting, preventing the default
NixOS path from falling into upstream's binary auto-install. On the normal
confirmation, choose Yes, not Update Nvim. Both hosts must be deployed with
the same qualified 0.13 build before using this launcher.
Failed SSH preflight is reported separately from an old/incompatible Nvim
version, so an offline client is not told to update the fleet.

Current upstream 0.13 changed the lifecycle described in the old assessment
below: SSH sessions with user activity survive link loss, `:connect` discovers
them, and detachable UI channels preserve their server. This configuration
marks its selected NAS editor's channels detachable, preserves modified
buffers when opening another file, and keeps the existing OSC52 copy-only
provider and pinned image.nvim native-UI adapter active in `nvim-remote`.
Desktop clipboard reads remain Kitty's existing prompted policy.

### What survives

The normal entry point is `vi file` in the NAS fish shell inside hc. The NAS
launcher sends a Kitty remote-control request through that terminal; Kitty
opens a separate local OS window even if another window gains focus. Its
client cwd is explicitly local home (`--cwd=~`); the NAS directory is separate
request data. No hc_addr user variable is copied to the editor or its held
local shell. `:detach` retains the editor; another `vi` from the same NAS
directory selects that editor and its unsaved buffers in a new OS window.
`:qall` ends it and refuses modified buffers unless saved or explicitly discarded.

An SSH loss ends the UI, not the dirty NAS editor. Native Kitty hold keeps the
same OS window available at a local fish prompt. Run local `nvim` and use native
`:connect`: a usable retained `nvim-ssh.<host>.<token>` tunnel is the fast path.
Otherwise use `:connect ssh://nas`, then remote `:connect` to choose the retained
editor. This is built-in Nvim recovery, not offline editing or an automatic
retry loop. Both link loss and deliberate quit can exit0, so no exit-code-based
restart loop is installed. Close the OS window or exit its local fish when
finished. Herdr retains the surrounding shell/harness PTYs independently.
Domicile-side warm switching is separate and is not implemented here.

NAS process loss is a separate case. Native swap is enabled in Neovim's
persistent state directory (`~/.local/state/nvim-remote/swap/` for this remote
editor). Swap periodically records in-progress changes without saving the
source file; `:preserve` forces an update. After a crash use
`NVIM_APPNAME=nvim-remote nvim -r` on the NAS to list recovery files, or add
`/absolute/file` to recover
from this app's swap directory. Inspect the recovered buffer before saving.
Swap can lag the most recent keystrokes; it is not autosave. Persistent undo
remains enabled for edit history after normal saves. Neither reconstructs a
running process's full window/plugin state after a NAS reboot.

`vi` reports whether Kitty acknowledged creating the OS window, not the eventual
editor exit status. Its launch acknowledgement has a 10-second timeout and is
never retried automatically: an uncertain reply must not create duplicate
windows. Commands after `vi` can run while the editor is open. `EDITOR` and
plain `nvim` keep their ordinary blocking behavior. Kitty's optional
`--wait-for-child-to-exit` is deliberately unused: an exit reply lost during
an hc viewer disconnect left the NAS launcher waiting for up to a day in an
isolated test, including after the same station was reattached.

Validation: `runtime-test -- python3 tests/native-nvim/test_launcher.py`, and
`runtime-test -- <nvim-0.13> --headless -u NONE -l tests/native-nvim/local.lua
<checkout>`. The latter captures OSC52 bytes instead of altering the clipboard.
`runtime-test -- python3 tests/native-nvim/native_ssh.py --nvim <nvim-0.13>`
imports the actual launcher module and runs upstream's SSH bootstrap over a
private transport fixture. It covers fresh attach, local tunnel reuse, a new
seat relinking to the same dirty server, empty bootstrap cleanup, separate
directories, and rejection of an old remote version before native connect.
Its Kitten shim validates `ssh`/`-T`/`-G` argv and delegates to fake SSH; it does
not qualify the real Kitty binary.
`runtime-test -- python3 tests/native-nvim/swap_recovery.py --nvim <nvim-0.13>`
modifies a private file's buffer, preserves swap, kills only its own editor,
and proves recovery without having saved the source file.

The 26 November isolated integration receipts also use actual Kitty 0.50,
OpenSSH and the pinned Nvim: severing the private SSH master with SIGKILL
leaves the same dirty NAS editor PID, and a fresh SSH opening restores it.
A private Kitty/hc/Xvfb test verifies the overlay request, original window
targeting across focus changes, and quoted file arguments. The initial
blocking variant also correctly returned child exit status, but its lost-reply
behavior above disqualified it for reconnecting sessions. These use private
homes and runtimes, never live user input.
Full managed startup on the candidate client/NAS wrappers loads all 32 plugin
specifications without error notifications; `nvim-remote` uses NAS plugin paths
and OSC52. That check exposed and fixed pipeline.nvim's missing Nix-managed
nui.nvim dependency. The actual Zenbook/NAS desktop clipboard and graphics
path remains deployment qualification.

`runtime-test -- python3 tests/native-nvim/kitty_window.py --kitty <kitty>
--hc <hc> --xvfb <Xvfb> [--dri-drivers <Mesa/lib/dri>]` runs actual Kitty and hc
on a private X server. It invokes the production NAS launcher over the hc
terminal while another tab is active, preserves literal arguments and creates
an independently listed Kitty OS window. It verifies acknowledgement returns
before the editor ends, and native hold leaves interactive local fish after
the mock editor exits. Neither the editor nor its held shell inherits hc_addr.
It also tests a missing acknowledgement fails within10 seconds without a
second launch. The local editor is a small test process; no live desktop,
clipboard or user terminal participates. This qualifies the GUI/control path
separately from the native SSH/Nvim tests; the combined managed native-hc-origin
flow still needs an authorised seat rehearsal.

## Historical retained-editor candidate (7 November)

Research and candidate implementation, 2026-11-07. Nothing here activates a
generation, changes a live Kitty instance, or restarts an editor or Herdr.

The useful Neovim boundary is already available in installed Neovim 0.12.4:
one NAS editor server per canonical directory, with a **local** native terminal
UI that connects over SSH/RPC and can close and reattach. The candidate adds no terminal emulator, rendering
frame interval, multiplexer prefix or browser terminal. Fish waits while its
editor runs; it does not parse and redraw the editor's keystrokes.

## What the 0.13 demo actually does

The user's exact source revision,
[`893d90f`](https://github.com/neovim/neovim/blob/893d90fced480d234e8eb1c3922c2ee5f898d3e4/runtime/doc/gui.txt#L143),
supports `:connect ssh://host`. It chooses a suitable remote Nvim or installs a
release, starts an editor with the reserved `nvim-remote` app name, forwards a
Unix socket over SSH, and attaches the local UI. It does not expose a stable
per-directory server identity. Its documentation says the remote editor stops
when the connection drops. The implementation's
[`serve()` cleanup](https://github.com/neovim/neovim/blob/893d90fced480d234e8eb1c3922c2ee5f898d3e4/runtime/lua/vim/net/_ssh.lua#L651)
sends SIGTERM to the server; swap files are retained for recovery. Preserving
an editor process through disconnect is a different behavior.

The current inspected master revision is `864f78836499f8b1c7317a1b8d3762c5c4935141`.
It additionally copies the local config into `~/.config/nvim-remote` on
connection, replacing that reserved config directory. It delegates plugin
installation to the config. The cited demo revision's docs do not yet describe
that copy step. See the pinned
[current GUI lifecycle documentation](https://github.com/neovim/neovim/blob/864f78836499f8b1c7317a1b8d3762c5c4935141/runtime/doc/gui.txt#L143).

This is useful for an unfamiliar remote host or a local UI that changes remote
targets. The daily workflow already has NAS files, tools and editor
configuration present. Its useful local UI/RPC boundary can be combined with
an independent retained NAS editor rather than that demo's connection-scoped
server. Installed 0.12.4 already supports this boundary; no second local
editing server or auto-install is required. The release page currently presents 0.13 as a
[development build](https://github.com/neovim/neovim/releases); NAS and compute
were measured running 0.12.4.

The native `:detach`, `--listen`, and `--remote-ui` lifecycle is the smaller
fit. A deliberately independent headless server keeps buffers, undo history,
window layout and unnamed drafts in memory after a UI disappears. Attaching a
new terminal UI avoids replaying a terminal recording to reconstruct Nvim.

## Candidate commands and state

The primary local frontend is `agency-kitty editor-local-attach --directory
/absolute/NAS/directory -- file.md`. It asks the NAS `dsh-editor` to ensure its
server, opens a private stock SSH Unix-socket forward, verifies the actual NAS
PID/API version through that forward, and starts a local `nvim --remote-ui`.
Only the UI and that private tunnel end on disconnect. This is the same native
UI/RPC boundary as the 0.13 demo, with independent server persistence and
directory identity.

`dsh-editor --directory /absolute/NAS/directory -- file.md` remains the explicit
NAS-side TUI frontend. It runs the UI on NAS and carries ANSI output over SSH;
that variant is distinct from the primary local UI. Canonical directories
are separate identities, including separate git worktrees. A symlink to an
existing directory resolves to the same identity.

- `dsh-editor --socket-only --directory DIR` ensures the server and prints its
  private Unix socket.
- `dsh-editor --no-attach --json --directory DIR -- FILE...` opens files without
  attaching a UI and returns metadata for a control sidechannel.
- `dsh-editor --list --json` lists known directory identities and live status.
- Native `:detach` closes the UI while retaining the server. Native `:qall`
  intentionally stops that editor; no task kills other directory servers.

The launcher uses an independent POSIX session with no inherited terminal or
stdio pipes. The NAS was read-only verified with `KillUserProcesses=false`
and user lingering enabled. The live process still ends on a NAS reboot,
explicit termination, or a crash. Persistence of a process and recovery from
its loss are distinct claims.

Private state lives in `$XDG_STATE_HOME/dsh/editor/<directory-hash>` (default
`~/.local/state/dsh/editor/...`), not in the repository. Runtime sockets are
below `$XDG_RUNTIME_DIR/dsh-editor`. Directories are mode 0700; WIP snapshots
are mode 0600. Changed buffers, including unnamed drafts, are checkpointed
after two seconds of typing inactivity and on insert/buffer/UI transitions.
The typing callback only rearms an in-memory timer. Native swap recovery is
also enabled for these durable editors. A checkpoint is not a promise that
the last keystroke survives an immediate SIGKILL or power loss.

Each snapshot is written, fsynced and atomically renamed, then indexed. A
fresh server opens indexed WIP as protected recovery buffers. It never
overwrites source files with those checkpoints. `:DshRecoverySave PATH`
explicitly chooses a destination; its `!` form is the deliberate overwrite
case. `:DshCheckpoint` and `:DshRecover` are available for inspection. Disk
write failures produce an error notification and remain in the server log.
The existing OSC 52 copy-only clipboard provider also applies when a durable
server has no SSH TTY. Clipboard reads retain the existing Kitty ask policy.

The integration is staged as a Home Manager option; no live generation was
activated by these tests. The intended `vi` integration opens the local RPC UI
for NAS files from either the local fish or an exact managed NAS terminal.
The NAS terminal callback must remain bounded and validate the exact parent
window, process, session and directory. `$EDITOR` and ordinary `nvim` keep their transient command behavior;
commit-message and harness `$EDITOR` subprocesses must still wait for editing
to finish.

`programs.agencyEditor.viAlias` now defaults to true when the editor module is
enabled, and supports both the NAS brain and desktop seat. Local fish's `vi`
starts the local native UI in its current terminal. In a managed NAS fish,
`vi` emits a typed request that native Kitty checks against the exact source
terminal, then opens the local UI in a separate window. The NAS command still
waits: `vi file; nextcommand` continues only after that UI exits. `:detach`
returns 0; explicitly closing the local UI window returns the corresponding
signal status while leaving NAS buffers alive. An interrupted SSH lifecycle
connection releases its exclusive client lease, retains the blocked NAS
request and editor, and re-emits a freshly encoded typed request on a fresh
persistent-terminal attach. It does not replay arbitrary terminal controls.
Ctrl+C in the original NAS terminal cancels that request and closes its UI.
Files remain NAS-owned; local `vi` does not silently choose a different editor
if the NAS path or required native frontend is unavailable.

The retained headless server cannot use image.nvim's ordinary stdout/ioctl
terminal assumptions. `kitty_image_remote.lua` qualifies the exact installed
image.nvim 1.5.1 module hashes, keeps its original backend and document
integration, and sends graphics through `nvim_ui_send`. A native Kitty DCS
query returns the real cell width/height; there is no guessed 8x16 geometry.
The first geometry response retries only image.nvim's own document discovery,
which may have run before any UI existed. A fresh UI invalidates the upstream
transmit cache and receives the retained image again. Changed upstream hashes
fail with an explicit qualification error rather than silently hiding images.

Multiple local terminal UIs can attach to one directory editor. Each receives
a separately addressed native cell query with an echoed nonce, including on
Neovim 0.12 where the response event does not identify its RPC channel. The
first remaining native UI anchors Neovim's shared logical image layout.
Original source pixels are retained and Kitty's native cell-relative graphics
placements scale them separately for each terminal's font/DPI. This avoids
enlarging a bitmap that was already downsampled for a smaller font. Viewport
crops are converted back to original source coordinates; upstream document
discovery, layout and backend remain in use. Native proof-35 attached two
actual UIs with 9x19 and 14x30 cells, verified the original 1280x640 pixels in
both graphics managers, preserved aspect ratio through a real split crop,
and retained correct geometry when the first UI closed.

## Ctrl+B and the left file tree

Dotfiles commit `d4bfa5ef79e5b80f8b4b670d794c451033cfce94` introduced the
universal Ctrl+B picker on 2026-07-15. It was a right split, used zmx, wrote a
pick file shared with a Kitty close watcher, then opened the selected file in
a new compositor window. Commit `20dfc9bc` removed those kittens. Its useful
gesture can be restored without restoring zmx, Herdr or the old workspace
model.

The new `agency_editor.py` helper toggles a left picker for the exact parent
Kitty window and session. Kitty 0.50 uses its native
[`window-dock`](https://sw.kovidgoyal.net/kitty/launch/#cmdoption-launch-type),
with a 28-column left edge. Installed 0.48 uses the existing splits layout's
horizontal axis and a split before the parent. The version gate is explicit;
0.50 flags are never sent to 0.48.

The NAS `dsh-editor-tree` payload uses the existing nvim-tree plugin. Selecting
a file emits one Kitty user variable containing a JSON directory/path result,
then exits. The local close watcher checks parent window id, child pid, NAS
host, session and directory before sending the result through `agency-kitty
edit`. That callback is checked again inside Kitty before a separate native
editor window is launched. There is no cross-host pick file or shell command
constructed from unquoted path text. The parent harness keeps its process and
terminal.

When Nvim is focused, a single Ctrl+B reaches its existing NvimTreeFocus
mapping. The helper uses Kitty's negotiated key encoder, including the
distinct Ctrl+Shift+B chord, instead of inventing raw escape encodings. Native
Nvim marks its window through `nvim_ui_send`, so the marker also crosses SSH
and native remote-UI channels. The UI wrapper clears its own marker on exit;
fish clears stale editor identity at the next prompt after an editor crash.

Kitty's built-in
[`choose_files`](https://sw.kovidgoyal.net/kitty/kittens/choose-files/)
is a useful fuzzy-picker alternative with JSON output and file previews. It
does not reproduce a persistent nvim-tree sidebar. The inspected
[`kitty-projects.nvim`](https://github.com/morgsmccauley/kitty-projects.nvim/tree/0570b5b748f1598e4fa8f5e8a21b0b6fad5193ec)
coordinates named windows and Vim session files; it is useful precedent for
editor identities but does not by itself preserve unnamed modified buffers
or supply the NAS transport boundary.

## Full harness history is a separate source

The existing
[`kitty-scrollback.nvim`](https://github.com/mikesmithgh/kitty-scrollback.nvim/tree/4994c85e0f291598d0748488653c83cb698fd281)
integration remains the direct terminal text reader. Kitty cannot reconstruct
semantic conversation turns after a full-screen TUI has overwritten them.
Native terminal history and Claude/Codex transcript exports therefore serve
different reading tasks. Reading an explicit harness transcript in Nvim can
go beyond the rendered viewport while leaving the live terminal renderer
untouched. That bridge is implemented by the parallel capabilities work, not
by adding an alternate screen renderer here.

## Verification and its bounds

All experiments ran on staged non-secret source on strix-coordinator through
the target's `runtime-test`. HOME was unchanged in the passing native proof;
private XDG config/data/cache/state and a test command PATH were used. No live
runtime, editor, physical display or credentials were accessed.

The integration/identity suite uses real installed Nvim for daemon
launches, concurrent canonical-directory identity, literal path arguments,
native UI death and reattachment, named and unnamed WIP after daemon SIGKILL,
explicit recovery save, and failure reporting. Identity checks and both Kitty
version branches have bounded control tests.

The real native proof used Kitty 0.48.0, a private headless Domicile desktop,
installed Nvim 0.12.4, upstream nvim-tree revision
`7e1da84aaffb413e1fa47b3895e5caa12501142d`, and the repository's actual Nvim
mapping template. It measured a 27-column left tree (the parent was its right
neighbor), selected a file into a new editor window, verified single-press
Ctrl+B without another Kitty pane, closed and reopened the editor UI, and saw
the same server pid and unsaved text with the original source file unchanged.
The SSH command boundary was explicitly replaced by a local command fixture;
this does not claim an end-to-end SSH deployment or physical key-to-photon
latency measurement.

The built Kitty 0.50 candidate was then run through the same native fixture.
Its native window dock measured exactly 28 columns to the left of a 127-column
parent. File selection opened a separate native editor window; one Ctrl+B
reached Nvim; closing and reopening the UI retained server pid 1031 and the
unsaved buffer. The source file and parent process were retained. Receipt and
screenshot are in
`/home/tom/agent-work/kitty-consolidation/nvim-editor/native-proof-20261107-233819/`.
This candidate test still replaces the SSH command boundary explicitly; the
independent stock-SSH fixture in the dedicated Agency Kitty repository covers
real SSH bootstrap, PTY allocation, shell integration and reconnect.

Passing native receipt and screenshot on compute (repeated after final
checkpoint and selection validation):
`/home/tom/agent-work/kitty-consolidation/nvim-editor/native-proof-20261107-231554/`.
The fixture's Domicile teardown return code 1 is retained in its receipt, as
the private desktop is deliberately interrupted at the end. Initial fixture
failures and logs remain alongside it; they exposed actual unsupported
launch flags, temporary `sys.path` restoration, and interactive Nvim control
client startup. The fixed RPC clients are explicitly headless with no init;
the native UI attaches with `-u NONE` because the server already owns config.
Remote editor/picker commands explicitly request an SSH PTY (`-tt`); a remote
command otherwise does not guarantee the interactive terminal required for
single-key input. Async sidebar callbacks also validate their identity
envelope, just as editor-open callbacks do.

Reproduction from the staged directory:

```sh
fleet-exec strix-coordinator --cwd /home/tom/agent-work/kitty-consolidation/nvim-editor -- \
  /home/tom/.local/bin/runtime-test -- python3 -m unittest discover \
  -s tests/dsh-editor -p 'test_*.py' -v

fleet-exec strix-coordinator --cwd /home/tom/agent-work/kitty-consolidation/nvim-editor -- \
  /home/tom/.local/bin/runtime-test -- env \
  KITTY_EDITOR_NVIM_TREE=/home/tom/agent-work/kitty-consolidation/nvim-editor/nvim-tree.lua \
  python3 tests/dsh-editor/native_editor_ui.py

# The same native proof against a separately built 0.50 candidate:
fleet-exec strix-coordinator --cwd /home/tom/agent-work/kitty-consolidation/nvim-editor -- \
  /home/tom/.local/bin/runtime-test -- env \
  KITTY_EDITOR_KITTY=/nix/store/rsa87scsxdhcdczvqqmlli13kmf4pclc-kitty-0.50.0/bin/kitty \
  KITTY_EDITOR_NVIM_TREE=/home/tom/agent-work/kitty-consolidation/nvim-editor/nvim-tree.lua \
  python3 tests/dsh-editor/native_editor_ui.py
```

The branch is a reviewable candidate. Home Manager activation and the
combined Agency Kitty fragment remain root integration steps; no running
terminal config was reloaded here.
