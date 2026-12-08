# Recovering the existing terminal/editor window after a connection loss

3 December 2026. Dedicated source and runtime qualification on Strix. No
Zenbook contact, real NAS core/harness manipulation, Domicile layout change,
fleet activation or clipboard access. The results below distinguish a live
NAS process from a surviving local terminal UI. No recovery configuration was
installed in this lane.

## The useful answer

**Native hc already reconnects its existing viewers across a dropped machine
connection. Ordinary Claude Code, Codex and other NAS TUIs do not need a new
Domicile reconnect loop.** The NAS program keeps running; only the client's
view/input is unavailable. Actual private-core tests retained the same local
attach process, PTY and remote program, with no second station.

**The selected native Nvim client behaves differently.** Short TCP stalls can
resume, but destroying the SSH tunnel makes this pin's local TUI exit. The NAS
editor and dirty buffers survive, but the client is not an automatic reconnect
loop. Its exit status was **0 both for a broken tunnel and for an intentional
remote `:qall!`**. Blindly restarting on exit would reopen an editor the user
deliberately ended.

**Nvim does already have built-in recovery.** Its native `:connect` picker,
cached tunnel addresses and remote peer selection are the intended recovery
mechanisms; no custom session registry is required. The narrower missing
behavior in the test is automatic retry by that already-running local TUI
after a fully broken tunnel. See the current-upstream check below. A claim
that Nvim has not considered disconnect recovery would be wrong.

There is an upstream-native way to retain the window without inventing a
supervisor: **Kitty 0.50 `launch --hold` runs the configured local shell after
the command exits.** The exact native backend was tested with remote Nvim:
after SSH loss it returned to interactive local fish; issuing the native
reconnect command from that fish reused the **same PTY and hold-owner PID**, the
same NAS Nvim PID, and both dirty buffers. This is a safe explicit reconnect
affordance, not automatic network reconnection. Intentional Nvim quit also
returns to fish; closing the OS window or exiting that local shell still closes
the window. No loop resurrects the editor.

| Event | Native hc attachment | Direct native Nvim UI |
| --- | --- | --- |
| Brief stall, same TCP connection resumes | Existing attach resumes | Existing UI resumes |
| SSH dies while NAS remains healthy | Machine connector retries; existing viewer reattaches automatically | TUI exits; retained NAS editor needs another UI connection |
| User types after hc reports the line down | Input is discarded, not replayed later | Frozen display is not offline editing |
| Local hc core/socket dies | Attach exits, although remote program can survive; separate recovery case | Independent of the native Nvim transport |
| Intentional remote Nvim quit | Not an hc lifecycle event | UI exits 0; `--hold` leaves local shell, without restarting Nvim |

## hc: the mechanics are already upstream

Pinned hc 0.1.22 keeps relayed viewer streams open when a machine line ends,
prints `[line to nas lost; reconnecting...]`, and automatically dials again.
When a new line is established, it attaches each waiting viewer on the **same
local channel**, restoring the screen and carrying current size/display facts.
The upstream implementation also preserves active-viewer sizing rather than
letting an older hidden viewer seize geometry on recovery.

The ordinary program on NAS is not behind the client SSH PTY. Its NAS holder
and terminal remain alive when the machine connection disappears. A synthetic
worker's progress counter advanced **20 → 26 while the line was unreachable**,
with the same remote PID52; the client's attach PID57 remained open. A model
TUI can therefore keep doing NAS-side work while its laptop display looks
frozen, assuming the NAS and its own external service connections are healthy.
No real Claude/Codex login or model request was needed to test this terminal
lifecycle property.

The native source deliberately drops input sent after the line is down. In
the test, a brief stall's `S` arrived when its original TCP connection resumed;
`L` and `X`, typed into known disconnected gaps, did not arrive after a new
connection. Total program input was exactly `ASBC`. An application must not
advertise those gaps as local offline composition.

This does not mean recovery is instantaneous. Upstream retries grow from
250 ms to a maximum30 seconds. Upstream's default silence threshold combines
30 seconds `machine_timeout` and15 seconds heartbeat. **The selected fleet
client config overrides machine_timeout to10**, giving a25-second no-byte
threshold with the default heartbeat; ordinary SSH keepalive is15 seconds with
three misses. These are source-derived controls, not measured laptop outage
percentiles. The private test accelerated machine_timeout to2 seconds and
heartbeat to500 ms, observed the unreachable transition at about4.55 seconds,
and then proved recovery. It must not be quoted as production reconnection
time. Native `hc machine connect nas` is available to request an immediate dial
instead of waiting for the next retry; there is no need to add another desktop
poller just to duplicate the connector.

The local core is a separate failure boundary. Intentionally killing only the
private local core made its attach process exit0 and display a reattach hint;
the remote program stayed alive. Reconnecting with its original `nas/t1`
identity is safe; creating a new station is not a substitute. Explicit detach
also exits normally, so an exit-status-only hc supervisor would have the same
intent problem. Network recovery itself does not require that supervisor.

Primary source: [remote machine supervisor](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/remote.rs#L273),
[relayed viewer reattachment and input handling](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/remote/viewers.rs#L25),
[attach core-loss exit](https://github.com/herdrdev/herdr-core/blob/v0.1.22/crates/herdr-core/src/attach.rs#L328),
[fleet timeout override](https://github.com/mecattaf/dotfiles/blob/b238b6a4e5468c3df98d6c7314455c688c7d0b3d/home/dot_config/herdr-core/client.toml#L8).
The upstream remote test also explicitly tests a viewer riding out a dropped
line; this lane ran its own real OpenSSH/PTY proof rather than merely citing it.

## Native Nvim: public reconnect is explicit, not a resident client retry mode

The exact pin's help documents recovery as `:connect ssh://nas`, followed by
`:connect` on the remote to select the previous session. The existing native
adapter additionally discovers the retained editor by directory identity.
Its reusable NAS buffers do not imply that the original local TUI remains
alive. `:detach!` protects server lifetime; it is not a local UI retry option.

The pinned TUI's public `connect`/`restart` events can switch a live UI to a
specified server, and a requested `:restart` has a dedicated reattachment path.
They are not a general retry handler for an arbitrary closed SSH channel. The
native SSH runner keeps an orphan/tunnel for documented reconnection cases,
but its `on_exit` cleanup and idle reaper are not a network retry daemon. No
public resident fallback/retry option was found in the checked pin. The actual
SSH-reset test confirms the TUI ends rather than staying at a local command
line where another `:connect` could be typed.

Keep the distinction from a NAS editor crash: native swap covers recovery of
some dirty data after process loss; this task tests a still-running NAS editor
and client transport failure. It does not promise that arbitrary unseen keys
or post-swap crash input are recoverable.

Sources: [pinned lifecycle/reconnect help](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/runtime/doc/gui.txt),
[pinned native SSH runner](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/runtime/lua/vim/net/_ssh.lua),
[pinned TUI event/lifetime implementation](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/src/nvim/ui_client.c).

## Current upstream has explicit reconnect support

Checked upstream HEAD `df50a4ebd6ee01f5063b9bcb12037494680a4116`, committed
2026-12-03 at11:04:55 UTC. Both `runtime/lua/vim/net/_ssh.lua` and
`src/nvim/ui_client.c` are byte-identical to the tested8cf5599 pin. The current
GUI help still describes native reconnect rather than a new retry option.

- [PR42773](https://github.com/neovim/neovim/pull/42773), merged November10,
  explicitly implemented reconnect after disconnect/detach: remote user-active
  editors remain alive, and native `:connect` can relink the tunnel to them.
- [PR42985](https://github.com/neovim/neovim/pull/42985), merged November25,
  keeps a detached local tunnel server for up to8 idle hours, allowing the fast
  native path `:connect nvim-ssh.<host>.<token>` while that tunnel remains usable.
  It also labels detached SSH sessions in the native picker and adds completion.
  Once that cached tunnel is gone, the documented path is `:connect ssh://host`
  followed by remote `:connect` to choose the retained editor. This cache is not
  a guarantee that a completely dead SSH transport automatically revives.
- [Current native GUI help](https://github.com/neovim/neovim/blob/df50a4ebd6ee01f5063b9bcb12037494680a4116/runtime/doc/gui.txt)
  describes the picker, recent activity and SSH host discovery. Current news
  says `:connect!` was removed; bang is not an unmentioned automatic-retry mode.
- [Issue42653](https://github.com/neovim/neovim/issues/42653) tracks improving
  remote-session management UI. [Issue42710](https://github.com/neovim/neovim/issues/42710)
  concerns retaining additional addresses across deliberate `:restart`; neither
  is evidence of a shipped arbitrary-network-loss auto-retry flag.

The design recommendation is therefore to use these existing native menus and
addresses first. Kitty hold is only a way to keep the OS window available after
its TUI exits. It is not a replacement reconnect protocol, and retaining a
custom per-directory request is optional launcher convenience, not a prerequisite
for native recovery. Public-source snapshots and API metadata are saved beside
this report; no upstream issue was filed.

## The smallest supported window-recovery arrangement

For hc, keep the selected local hc machine attachment. Retain the NAS station
identity in the client window; let upstream own retries and repaint. Do not
launch another Claude/Codex instance because the display stopped updating.

For the separate native Nvim OS window, use Kitty's native hold feature if an
explicit same-window recovery path is wanted. Exact0.50 source constructs
`kitten run-shell --shell=<configured shell> ...` for hold; its help says it
runs the shell after the launched command exits. With `shell fish`, that is a
**local** fish fallback, not another remote login shell. It preserves the
window while an explicit native reconnect is performed. It has no automatic
"rerun previous command when Wi-Fi comes back" feature.

The actual probe reused its original native client command and the original
request environment in the existing terminal, not the NAS `vi` launcher that
would create another OS window. A simpler user-facing recovery can use the
native `:connect` picker and retained session instead. Keeping the original
file/directory request is optional if a direct reconnect action is later wanted.
Keep client cwd explicitly local; a NAS OSC7 path is not a client cwd.
The tested environment retained PROBE_ROOT/PROBE_FILE and the local cwd; the
Nvim child reconstructed its request from those values. Production launch
should deliberately preserve its equivalent request context.

If the desired future UX is completely automatic Nvim reattachment, that
requires a reliable positive termination/intent signal beyond exit code. This
lane does not propose stdout parsing, a shared closed-marker file or a custom
editor daemon. Querying the retained NAS peer after connectivity returns can
confirm a session still exists before **offering** reconnect, but existence
alone does not distinguish an intentional `:detach` from an accidental drop.
The explicit native hold/reconnect arrangement avoids guessing.

This arrangement is independent of Domicile warm switching. Keeping/hiding the
OS surface and recovering its transport are different responsibilities. A
desktop/client reboot that destroyed all windows is another restoration task;
the network-drop tests do not claim to reconstruct a whole desktop session.

Sources: [Kitty launch/hold](https://sw.kovidgoyal.net/kitty/launch/),
[Kitty invocation hold](https://sw.kovidgoyal.net/kitty/invocation/),
exact0.50 [launch.py](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/launch.py:240)
and [cmdline_for_hold](/nix/store/gkd0gzjsjyql45awkrda8xc4nqflb4qn-kitty-0.50.0/lib/kitty/kitty/utils.py:1171).

## Runtime receipts and boundaries

| Proof | Result |
| --- | --- |
| hc same connection stall | Same attach PID57 and NAS program PID52; input resumes |
| hc forced SSH reset | Same attach/PTY, same remote program, one station; automatic reconnect |
| hc disconnected program progress | Counter20→26 before the line returns |
| hc silent blackhole | Existing attach survives; automatically recovers; gap input is discarded |
| local hc core death | Attach exits0, remote program survives, explicit reattach needed |
| Native Nvim broken SSH | TUI exits0; named and unnamed dirty buffers remain |
| Native Nvim intentional remote quit | TUI also exits0; cannot classify from status |
| Native Kitty hold + real Nvim reconnect | Hold-owner PID8 and PTYfd5 unchanged; NAS Nvim PID139 unchanged |
| Dirty buffer retention after same-PTY reconnect | Named and unnamed buffers retained |
| Intentional quit under hold | Local interactive fish remains; no automatic reopen; local `exit` closes it |

All executable work used `fleet-exec strix-coordinator` with target-side
`runtime-test`, private HOME/XDG directories, disposable SSH keys and private
loopback SSH/proxy endpoints. The hc probe uses the upstream HC_SSH test hook
to select that private real OpenSSH command, rather than a mock byte transport.
The Nvim probe uses actual Kitten0.50, native Nvim8cf5599 and private OpenSSH.
These are real process/PTY/protocol checks, not graphical Kitty/Domicile seat
tests or physical Wi-Fi measurements. No full managed plugin stack or real
agent harness was launched.

Evidence beside this report:

- `hc-same-window-probe.py`, `hc-same-window-results.json`, and
  `hc-same-window-progress-probe.log`.
- `nvim-client-lifecycle-probe.py`, `nvim-client-lifecycle-results.json` and log.
- `nvim-native-hold-probe.py`, `nvim-native-hold-results.json`, and the passing
  `nvim-native-hold-probe-v3.log`.

Failed hold-fixture attempts are retained: the first lacked fish's DA0 terminal
query response, so the real fallback shell was still negotiating with the fake
terminal; the second sent a shell command before the old Nvim UI had finished
quitting. The final fixture waits for a new native fish OSC133 prompt marker
before sending shell input. These were test-owner/terminal-emulation mistakes,
not fixes to Kitty or Nvim, and were not counted as passes. No unexpected
coredump or live service incident occurred.

Successful private roots: `/tmp/dotfiles-next-pass-20261203/hc-recovery-47xfrequ`,
`/tmp/nd-2jl1ep3s` and `/tmp/nd-nke9_6kd` on Strix. Namespace exit and explicit
cleanup ended the private hc cores/workers, SSH daemon, proxy and local UIs.
Only selected non-secret JSON/logs were copied to NAS; private generated key
directories were not archived.
