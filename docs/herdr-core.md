# hc terminals on the NAS and the seat relay

hc (`herdr-core`, github.com/herdrdev/herdr-core, Apache-2.0) is the terminal
runtime that carries Tom's Mod+Enter stations and the floor's workers on the
brain host. The seat has a small local core that holds the native connection
to the NAS; programs and their persistence remain on the NAS. Each core uses
its machine's default session and local runtime socket. Herdr v1 (`herdr.service`,
`home/herdr.nix`) is a separate program and is not changed by any of this.

## What is declared

| Where | What | Hosts |
|---|---|---|
| `home/herdr-core.nix` | the `hc` and `herdr-core` package, `pkgs.llm-agents.herdr-core` | every host |
| `home/herdr-core.nix` | clean-start `hc-core.service` and the config link | brain and seat |
| `home/dot_config/herdr-core/config.toml` | plain fish, `notes = true`, `draft_wait = 60`, `headless = "120x40"`, no `socket` | brain |
| `home/dot_config/herdr-core/client.toml` | relay config with `notes = false`, no `socket` | seat |
| `modules/herdr-core.nix` | `kitty.terminfo` system-wide, so `xterm-kitty` resolves for every terminal | brain |
| `home/dot_local/bin/hc-restart-clean` | restart the core from a clean environment after an upgrade | linked everywhere, meant for the NAS |
| `tests/hc-core/` | eval asserts (`checks.hc-core`) and `smoke.sh` against a private core | |

`hc-core.service` is a oneshot: `herdr-core server start` from the user
manager's environment, minus the per-launch names a Claude Code or DSH shell may
have imported (`CLAUDECODE`, `CLAUDE_CODE_*`, `CODEX_THREAD_ID`, `DSH_*`,
`CLOUDFLARE_API_TOKEN`) and hc's own selectors (`HC_SESSION`, `HC_SOCKET`,
`HC_TERMINAL_*`). It then stays "active (exited)". The core and the holder run in
hc's own transient units (`hc-serve-<hex>`, `hc-hold-<hex>`, guarded by
`hc-shutdown-<hash>`), which supervise them: the holder owns every PTY and
respawns a crashed core after 3 s. The unit has no `Restart`, no `ExecStop`, no
`Environment`, and `KillMode=process`, so stopping or restarting it ends
nothing. It is wanted by `default.target` (linger keeps it up with no login)
and carries `X-SwitchMethod=keep-old`.

The NAS config is a single-file raw link into `~/mecattaf/dotfiles`:
hc reads its keys per use, so an edit takes effect at the next spawn,
attach or note, with no rebuild and no restart. `~/.config/herdr-core/` stays a
real directory. The seat's config and launchers come from its Nix generation;
preparing a branch or building a system does not change the running seat.
Machine registration happens on the first terminal launch, not during Nix
activation, so activation does not need a connection to the NAS.

## Start, upgrade, stop

- **Start.** `systemctl --user start hc-core.service` (or the next boot). With a
  core already answering on `default.sock` it is a status call and changes
  nothing. A switch that adds the unit starts it once: sd-switch (0.6.3 on the
  NAS, 0.6.4 elsewhere) starts every inactive unit wanted by an active target
  unless it is `stop-only`, and `keep-old` does not prevent that first start.
  After that, `keep-old` means a switch never re-runs it.
- **Check.** `/etc/profiles/per-user/tom/bin/herdr-core server status --json`
  (version, `installed_by: nix`, live terminals); `systemctl --user list-units
  'hc-*'` (one `hc-serve-*`, a `hc-hold-*` once a terminal exists). The core's
  environment, names only: `herdr-core exec env | cut -d= -f1 | sort`.
- **Upgrade** after a fleet switch moved the package: from a plain ssh shell on
  the NAS, outside any hc terminal, run `hc-restart-clean`. It runs the new
  binary's `server restart --fresh` with only `PATH` (fixed), `HOME`, `USER`,
  `LOGNAME`, `SHELL`, `LANG`, `XDG_RUNTIME_DIR` and the NixOS pointers
  `LOCALE_ARCHIVE`, `TERMINFO_DIRS`, `TZDIR`. Programs keep running: the old
  holder drains with its terminals, new terminals go to a new-build holder.
  `systemctl --user restart hc-core.service` does not upgrade a running core.
  Keep the old store path alive until its holder has drained, or a later crash
  of that holder's core cannot be respawned (inferred, not measured).
- **Stop everything** (every program ends): `herdr-core server stop`, typed by
  a person, after `herdr-core ls` shows nothing anyone needs.

## The never-list

- No `hc update`, `hc machine update` or `hc machine add --install`: they copy
  a binary to `~/.local/bin/herdr-core` and restart the core from it, off the
  Nix pin.
- No unit wrapping `herdr-core serve`, and no `Restart=` on a core unit: `serve`
  exits 0 when another core holds the lock, and a restarting unit fights
  `hc server restart` and the holder's own respawn.
- No `hc server start` or `restart` typed inside a Claude Code session against
  the live runtime: a core started there gives that session's variables and
  tokens to every terminal. A bare autostarting `hc` command where no core runs
  does the same.
- One default core per machine; no extra `HC_SESSION` outside tests. Tests use a private core
  under `~/.local/bin/runtime-test` (`tests/hc-core/smoke.sh`).
- No template named like a binary in `~/.config/herdr-core/templates/` (it
  shadows that binary for every caller). Dotfiles installs none.
- Bare `hc` on the NAS is the hand-installed 0.1.21 in `~/bin` until the
  cutover; use `/etc/profiles/per-user/tom/bin/herdr-core` by absolute path.

## How Mod+Enter uses it

Domicile's Mod+Enter opens Kitty with `domicile-terminal`. It connects to the
declared local relay core, verifies or registers its `nas` machine, creates a
NAS terminal through `terminal.run`, then runs local `herdr-core attach nas/tID`.
The terminal keeps `owner=tom ui=kitty seat=zenbook kind=shell`, no parent or
notifications, its remote working directory and Kitty's terminal identity.
The NAS supplies `xterm-kitty` terminfo. Kitty's `hc_addr` user variable keeps
the NAS-local id, so image paste continues to target the same NAS terminal.

The machine connection uses `domicile-hc-via`: pinned ordinary OpenSSH with
`-T`, then NAS `hc-station connect`. The latter checks the default core and
uses the clean systemd start guard before executing pinned `herdr-core connect`.
The helper only accepts the installed hc version's default-session connect
request; it cannot install/update hc or silently select another core. Python
handles startup only. Typed bytes travel through hc's native protocol.

This still uses SSH authentication and encryption. It removes the SSH login
PTY and remote interactive `hc attach`; a small local relay replaces that
path. See upstream's [machine workflow](https://github.com/herdrdev/herdr-core/blob/v0.1.22/docs/machines.md).

`ctrl+\` or closing Kitty detaches; the NAS program keeps running. To reopen
an existing station, use `domicile-terminal --attach tID`. A failed creation
or connection does not silently create another shell. `--plain` explicitly
opens a nonpersistent NAS fish over interactive SSH; `--local` opens local
fish, also available through Mod+Shift+Enter.

Fish starts directly in its terminal PTY. The core already has Nix's PATH,
and `fish/conf.d/hm-session-vars.fish` loads Home Manager values for every
fish. `--login` and an additional login-shell wrapper are unnecessary here.

## Ending idle stations: hc-reap

Closing a Kitty window only detaches, so stations pile up. hc has no
last-activity field and no idle reaping, so `hc-reap` (run on the NAS, by hand,
nothing schedules it) reads the kernel's view: a terminal's pts keeps atime =
last input and mtime = last output.

```
hc-reap                 # print the candidates, change nothing
hc-reap --hours 72      # a different idle limit (default 24)
hc-reap --kill          # kill, then rm, the candidates
```

A candidate is a live `ui=kitty` station that is not kept, not labelled
`reap=never`, not the parent of a live terminal, not working or blocked, not a
shell with a job in the foreground, and idle past the limit. Terminals without
`ui=kitty` are never listed or touched. It never starts a core: it checks that
the socket answers first and runs every hc call with a clean environment.
`tests/hc-station/test_reap.py` covers it (part of `checks.hc-station`).

## Transport validation and rollout

On 3 December 2026, an isolated Strix-to-NAS A/B/B/A test using hc 0.1.22 and
OpenSSH 10.4p1 measured 100 printable-key echoes per trial after warm-up:

| Route | Echo p95 |
|---|---:|
| Interactive SSH PTY, remote `hc attach` | 20.5–21.5 ms |
| Native hc machine connection, SSH without a remote PTY | 3.0–3.8 ms |

Every reply carried a fresh trial nonce and sequence number to exclude
attachment history replay. These are input-to-echo measurements on wired
compute, not physical display latency or a claim that Wi-Fi stalls are fixed.
The interactive path's SSH packet pacing was unchanged before and after the
Domicile update; this improvement does not establish the regression's onset.

The NAS `hc-station connect` helper must be available before enabling the
new seat launcher. Build and rehearse the candidate in isolated runtimes on
Strix. Deploy the seat only after Tom says its live terminals are safe to
change; no restart of the NAS core is needed.

## What is retired

The NAS cutover that follows the switch landing this file (planned for the
night of 25 to 26 Nov 2026; its receipt says whether it ran) retires:

- the two hand-started 0.1.21 cores (`hc-serve-*` from
  `~/.local/share/herdr-core/0.1.21/`: the default session, and the `kitty-hc`
  session from the 19 Nov qualification), both empty, stopped;
- `~/bin/hc`, `~/bin/herdr-core` and `~/bin/hc-kitty`, moved to
  `~/.local/share/herdr-core/retired-20261126/`;
- the hand-written `~/.config/herdr-core/config.toml` (it has `notes = false`,
  `headless = "80x24"`), moved there before the switch, so Home Manager's link
  needs no backup file.

Left for Tom: `~/.local/share/herdr-core/0.1.21/`,
`~/.local/state/herdr-core/kitty-hc/` and `~/.config/herdr-core/pulse-client.conf`.

## Still unverified

- `headless = "120x40"` is the Zenbook window size from the 21 Nov notes; the
  desk check (`stty size` in Tom's usual window) is owed.
- The unit under the real user manager (core and holder moving into their own
  `hc-*` units, the core's environment names) is checked at the cutover, not by
  the smoke, which runs without a user manager.
