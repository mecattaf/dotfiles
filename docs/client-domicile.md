# Domicile on the Zenbook

Domicile is the only physical desktop. `hosts/client/default.nix` imports
`modules/domicile.nix`; greetd starts its physical-session launcher once and
returns to a console shell after exit. No Sway, Niri, Vicinae, Mako, Waybar,
Kanshi, external launcher, clipboard daemon or gamma relay is installed.

## Edit a preference

Use **Settings → Shortcuts** on the Zenbook or edit
`~/.config/domicile/domicile.json` there. From the NAS, `ssh client` reaches
the same file. Domicile watches its directory. Saving a shortcut takes
effect in the running shell. Reset removes the override. Keep one regular
config file in that directory. A link into the store makes it read-only.

The NAS tracks a baseline in `home/dot_config/domicile/domicile.json`.
Home Manager copies it once when no user config exists. Later activations
leave a file edited in Settings or by hand alone. To review a change from the NAS, run
these commands in the dotfiles checkout.

```bash
candidate=$(mktemp)
ssh client 'cat ~/.config/domicile/domicile.json' > "$candidate" &&
  diff -u home/dot_config/domicile/domicile.json "$candidate"
```

Copy back only the preferences you intend to version. Review the diff for
personal data before committing. The first copy is owned by the user with mode 0600.
Keep font files on the NAS. Only installed family names appear in JSON.
The console trial and stock recovery keep a separate checked Manganese
entry in `modules/domicile-session/stock.tsx`.

The legacy Imagine input in the flake supplies checks and snapshot helpers.
The running Imagine release is selected separately as described below.

The pin follows the head of upstream's `stable` branch, the newest main
revision whose `platform/core/engine/engine-official.nix` and
`engine-release.nix` carry the same `identity`, so `engine-pin.nix` selects
the official (optimised) engine. An arbitrary main revision can select the
checked DCHECK build instead, as `f99eb92d` did (engine `416a20e`). Before
moving the pin, compare those two identities at the chosen revision.

Domicile owns Finder/application launch, clipboard, notifications, screenshots,
recording, native input settings and quick settings. Finder includes Quick
settings plus direct dock audio routes and INZONE noise controls. `zoneout`
remains available for explicit hardware volume/balance values. The retired
fzf desktop menus and compositor-specific scripts have been deleted. `fzf`
remains a terminal tool for interactive shells.

Meta+Return opens a fresh NAS terminal; Meta+Shift+Return opens a local recovery
terminal. Meta+j/k switch outputs. The existing Imagine workspace, chat and
terminal policy is retained. NAS continues to own Herdr and agent sessions.
Client notification clients use the desktop's notification service.

NAS Kitty windows follow the running program's title, so the Imagine shell and
`domicile list-windows` can show which chat is open. Their application class
stays `domicile-terminal`; window-to-session lookups use the native PID and
Kitty's `hc_addr` user variable rather than matching a title.

The terminal uses hc's native client machine association and relay. Its guarded
`--via` command replaces itself with non-PTY SSH to NAS; the pinned host key,
Tailnet destination, keepalives and clean-core guard remain. There is no outer
interactive SSH attach. hc reconnects its machine line while retaining the
NAS station and local viewer. See [the native route](herdr-core.md).
`domicile-terminal --attach t25` restores a known station and never creates
one or falls back to a plain shell. Mod+Return creates a new station.

### Manual warmth and browser appearance

The Zenbook uses `shell_options.nightLight.schedule` set to `off`. The
Night light tile remembers its state until the next press. Switching the
schedule on again allows sunrise and sunset to change the state.

Set profile names and colors under Settings → Profiles. The default profile
keeps its ID and uses the initial of its name on the toolbar. The ordered
list `shell_options.imagine_swatches` supplies the accent and profile choices.

Settings → Flags or `domicile://settings/flags` saves two scrollbar choices
to the same JSON file. The physical launcher reads the two recognized keys
with `modules/domicile-session/browser-flags.jq` on a normal Imagine login.
Enabled selects forced overlay mode or the browser theme. Default removes
an override. A change takes effect at the next desktop session because
Chromium reads feature flags on startup. Changing these choices requires
no system rebuild. The launcher ignores other keys, and leaves console
trials, recovery and custom config paths alone.

### Browser and capture shortcuts

Mod is Super. Mod+N opens a separate floating Domicile browser window.
Mod+T joins the focused group with a browser tab. Type straight into the
address field. Ctrl+L and Alt+D select it again. Escape returns to the page.
Mod+U hides or restores the address bar. Ctrl+W closes the active browser
tab. Open the browser menu for per-site protections. Search for Domicile
Browser in the Mod+Space or Mod+D launcher. Ctrl+N launches Chrome across
the desktop. Ctrl+Shift+N opens an Incognito window, as does Mod+Ctrl+N.
The global Ctrl shortcuts take precedence over the focused application.
Use `domicile://settings`, `domicile://settings/shortcuts` and
`domicile://history` for the desktop's own pages.

Mod+S or Print opens the screenshot picker. Ctrl+C copies, Ctrl+S saves
and Escape cancels. During area selection Escape goes back and Ctrl+Escape
cancels the whole capture. For annotation, start with Mod+Shift+S from the
desktop and choose Ctrl+S. Satty opens the saved original. Save in Satty
to create a separate `-annotated.png`. Mod+Ctrl+Shift+S keeps stacking.

### Find a running NAS terminal

In a NAS terminal, Mod+U toggles Imagine's address bar above Kitty.
`terminal://nas/t25` identifies the same terminal hc calls `nas/t25`.
Select an open terminal to focus its window. For a live station without a
matching window, Imagine can run the configured terminal command with
`--attach t25`. The current station keeps running.

Mod+Ctrl+Shift+Enter opens the same live list as the launcher’s Herdr
terminal entry. The provider `domicile-terminal --connect --list-views`
takes Kitty PID and pidfd inode pairs. `--connect` permits waking the local
relay and asking hc to connect its already registered NAS machine. Omitting
it leaves the query read-only. Neither path registers a machine.

The snapshot includes Kitty stations for this user and seat and native
terminals on the same NAS core, including Agency floor workers. The adapter
rejects conflicting owners and seats. Rows carry the address, title,
matching PID, agent name and activity when reported. Ambiguous addresses
and viewer labels are omitted. hc 0.1.23 has no active viewer count. A
missing PID means no match on this desktop. Other clients could be attached.

The XDG handler `domicile-terminal-url.desktop` accepts one canonical
`terminal://nas/t…` link. It checks the configured route and exact live
address before passing the URL as one argument to `domicile send-shell
terminal-url`. Unknown hosts, commands, query strings, stale addresses
and ambiguous results stop there. A link can focus a window or attach an
interactive Kitty viewer. It cannot run a new task. Use ordinary click or
Ctrl+click in Kitty. When a terminal app grabs the mouse, use Kitty’s
existing Ctrl+Shift+click. Closing the viewer leaves the agent running.

### Reopen a closed NAS terminal

Mod+Shift+T takes the latest window from the current shell's shared history.
For a NAS terminal, Imagine runs the configured `imagine_apps.terminal_reopen`
command with the old Kitty PID and pidfd inode. The launcher hashes these with
the seat's boot ID and asks hc for the one live NAS station carrying that
`domicile.viewer` label. It starts Kitty with `--attach` and updates the label
for the new viewer. Imagine uses the launch's activation token to return the
window to its old workspace and slot.

This covers a single station per Kitty process. The most recent viewer owns
the label. Missing or ambiguous matches, including terminals opened before
labeling was enabled, never start a replacement shell. If the NAS was
offline or the history was lost on a shell reload, use
`domicile-apps terminal --attach t25` with the station ID from `hc ls`.

Fish `vi` in that NAS shell opens native remote Neovim in a separate local
Kitty OS window, with native hold returning to local fish if its UI exits.
Use Nvim's native `:connect` to recover a retained editor; there is no editor
retry loop. See [native editor lifetime and recovery](kitty-native-editors.md).
The local UI bypasses hc's terminal model. Clipboard image attachment in
Codex/Claude uses [the seat-side image path](hc-paste-image.md).

Web links keep Kitty's `open_url_with default`; the client declares Chrome for
HTTP/HTTPS. The fleet also supplies `BROWSER=desktop-web` and a desktop opener
that chooses Chrome for web addresses. A future Domicile-browser default must
update those desktop policy entries together; changing Kitty alone would
leave the other openers selecting Chrome. File hyperlinks have separate Kitty
remote-file handling and should not be treated as web-browser routing.

Imagine uses plain tree tiling by default; the scrolling layout was retracted
on 2026-11-19 ("i retract the scrolling window mgmt logic. prefer good old tiling.").
Meta+F cycles the nearest horizontal split and Meta+G the nearest vertical split
through one quarter, one half and three quarters; Shift reverses. Other siblings
share the remaining space proportionally. No split on that axis means no change.
`tiling: { gap: 10 }` adds 10 logical pixels between windows,
with no outer margin. Plain tiles have no individual title bar and restore all
four border edges. Tabbed and stacked groups retain their tab strips.
Window focus uses the existing Noir/Sway border roles from `home/themes/noir.nix`:
active `#555451`, inactive `#373735`, at 1px. The checked config bundles those
roles as `window-borders.json` and passes them to Imagine; it paints the actual
window border when focus moves. No separate near-black focus outline is used.

Meta+Ctrl+Space switches between Tiling and Floating; the rail also offers both.
Floating retains its geometric size presets and tab groups. Every decorated
float has three circles at the top right: green zoom, yellow minimize and red
close. Their centered SVG icons come from Manganese (maximize, four squares and
X); their existing actions are preserved. Tab strips reserve room beside tabs
and the new-tab button. The separate per-tab close X uses its original
Manganese color, without a red override.
Titles use the stylesheet paired with the installed Domicile SDK, including
its active-title text rule. Meta+minus restores minimized windows;
Meta+Ctrl+G keeps grouping. Meta+= remains true fullscreen.
Fake fullscreen remains future work.

Old saved scrolling mode choices migrate to tiling. No ribbon, viewport clipping,
Meta-wheel panning or scroll-position persistence remains. Mode choices survive
desktop starts; topology, native IDs and floating geometry stay process-scoped.
Solo groups suppress border paint without changing content bounds.

See Imagine's [desktop intent](https://github.com/agency-agency/imagine/blob/main/docs/DESKTOP-INTENT.md).
Shell changes use the existing watched-config/load-shell path; installing a
closure alone does not prove that a running shell has loaded it.

Duo uses two native DRM displays at scale 2, stacked at (0,0) and (0,900).
DuoDocked uses only the upper panel. With the ASUS PA27JCV attached, Duo5k
and DuoDocked5k keep those panel scales and positions and put the 5120×2880
external display at (1440,0), to the right of the upper panel, also at scale 2.
Its confirmed Domicile identity is `drm-1886053529622275`. The larger physical
text on the ASUS is intentional (Tom, 2026-11-10).

Meta+1–5 stay on the upper Zenbook panel; Meta+6–9 belong to the ASUS while
connected, including empty workspaces. Unplugging it returns 6–9 to the upper
panel; reconnecting restores their ASUS homes without moving their windows
between workspaces. Meta+0 stays on the lower panel, falling back to the upper
panel when the keyboard covers the lower one. Windows keep their horizontal
split layout on every display.

Domicile matches profiles against the exact set of connected monitors.
Explicit external-monitor profiles prevent hotplug from falling back to the
engine's default horizontal layout and scale 1. They precede the laptop-only
profiles; unplugging the monitor restores Duo or DuoDocked without changing
the laptop's scaling. Prior Kanshi panel temperatures are applied
through `displays.setColorTemperature(kelvin, displayName)`: upper 3850 K,
lower 3350 K. The shell applies these when displays appear; the compositor
retains/reapplies them across modesets. Fixed per-output temperatures replace
the scheduled global night light on this seat.

Input uses the documented native `input.touchpad` and `input.mouse` settings.
Keyboard repeat is explicitly 200 ms at 25 repeats per second through
`input.keyboard.repeat`, preserving Tom's preferred response in native clients
and browser pages instead of the upstream 500 ms default.
Touch and stylus devices map to their respective DRM panels. No reconnect
script is needed: Domicile applies settings to newly discovered devices.
Tom recovered Magic Trackpad tracking and scrolling by power-cycling it on
2026-11-08; that observation is not evidence of a compositor fix or a diagnosed
Bluetooth fault. No pinch tuning or experiment was performed.

Builds run on strix-coordinator after checking at least 25 GiB free. Runtime
experiments use target `runtime-test`. A system closure on disk does not change
the running engine. An engine update needs a physical login transition after
preserving live work; ordinary shell changes use the watched config. Never
restart Herdr or the user manager to perform this update.

From a physical recovery console, use `domicile-recover status`,
`domicile-recover check`, or `domicile-recover rescue`. Run `domicile` to enter
the installed desktop. `domicile-console-trial` uses the checked immutable
candidate without changing the installed system or kernel.

## The shell

Nix does not build or pin the shell. The flake owns Domicile, its engine, the
config builder, stock Manganese and the rescue shell. A
shell release is a plain directory on the client:

```text
~/.local/share/imagine-shell/
  releases/<rev>/   shell.js, options.json, policies.json, assets/,
                    package.json ({"domicile": {"shell": "shell.js"}}),
                    REVISION, app-modules/{settings,history}/ (optional)
  current -> releases/<rev>
```

- Build it on strix-coordinator (`shells/imagine/build-native.sh` in the
  Imagine tree), sync the directory to the client, then
  `domicile load-shell ~/.local/share/imagine-shell/releases/<rev>`. Windows
  stay open. A shell that fails to run is refused, and the desktop keeps the
  shell it had.
- Point `current` at a release only after it has loaded on this desk. The
  physical session resolves `current` and starts that release's `shell.js`,
  with `DOMICILE_APP_MODULES` set to its `app-modules` when both apps are
  there. Without `current` the config's Manganese starts, and
  `DOMICILE_STOCK_SHELL=1 domicile` or `domicile-console-trial` always start it.
- Load a release by its own path, never through `current`: the engine reads a
  shell's files through the path it was given, so a retargeted link would
  reach a running shell.
- A desktop started on a release keeps it across JSON edits. For recovery
  use `domicile-recover rescue`. To select an earlier tested release for the
  next login, point `current` at its directory. The regular JSON names the
  shipped Manganese shell as a fallback.
- Every release and Manganese share the shell origin, `domicile://shell/`. An
  app module's origin follows its canonical directory, so Settings and History
  storage starts over with each release.
- A prebuilt shell bundles its own SDK, and nothing checks it against the
  host. Build from a tree merged on the commit `domicile --version` reports,
  or one whose `platform/sdk` outside `component-library` is identical to it,
  and record both commits in `REVISION`.

## Repeating the fan and rendering measurements

From the NAS, run a passive observation of the existing client desktop:

```sh
domicile-perf record --label two-codex --seconds 30
domicile-perf latest
domicile-perf latest --json
domicile-perf compare /path/to/earlier-run.json
```

Runs are timestamped JSON files in `$XDG_STATE_HOME/domicile-perf` (normally
`~/.local/state/domicile-perf` on NAS). `latest.json` points to the last successful
run. A failed SSH connection, GPU restart or counter reset leaves it intact.
`~/.local/state/domicile-perf/run` retains the latest successful runner, so
`~/.local/state/domicile-perf/run latest` also works before the PATH command
is installed. The exact sampler source is retained by its SHA256 beside each run.
The JSON includes interval samples, means/ranges, actual running Domicile/engine
provenance, session age, display modes/scales, shell path, window sizes, power
profile, battery state and measurement CPU/read overhead. Endpoint snapshots also
record active DRM plane formats, scanout modifiers, sizes and pitches from debugfs
atomic state. Framebuffer IDs are omitted because ordinary page flips change them.
A changed modifier is reported separately from workload or display changes.
Missing or unreadable atomic state produces an explicit warning. This reads each
card twice per observation, outside the counter-sampling interval. Window text, titles,
URLs and process arguments are omitted. The source SHA256 identifies the sampler.
The label describes what the caller observed; it does not certify a static screen.

The SSH target defaults to `client`; `--host local` measures the local desktop.
Both need passwordless `sudo -n` to read RAPL and DRM counters. The collector
runs as root, but desktop CLI queries run as the desktop's user against the
socket found in its compositor environment. It refuses ambiguous desktops.
Nothing is installed on the target. There is no resident service or schedule.
It reads the real desktop, so this diagnostic is deliberately outside
`runtime-test`; it never starts a compositor, sources shell fragments, cleans
runtime directories, changes the shell, or changes window placement. Fixture
tests of the utility run under `runtime-test`.

For a reproducible workload, run this in an otherwise quiet visible Kitty:

```sh
domicile-perf animate --hz 10 --seconds 60
```

It changes one terminal character ten times per second and exits. Measure from
another agent or terminal with `record --label one-spinner-10hz --seconds 30`.
Keep the measurement terminal static or hidden. A busy agent's progress indicator
can itself cause redraws; keyboard idle time is not proof of a static screen.
The fixture is a proposed repeatable workload, not a completed equivalence test
against Codex's rendering behavior.

Use the same display layout/scales, power profile, shell, terminal geometry,
workload rate and warm-up for each comparison. Measure a fully static desktop,
one animated terminal on an internal display, one on the 5K, then both displays.
Allow the temperature to settle and repeat conditions in reverse order to check
thermal history. `--delay 30` allows a one-shot settling interval before sampling.
Do not stop live sessions to obtain a static baseline: wait until they finish.
Each record is one labelled observation, not an automated pass/fail verdict.

GPU percentages are render-engine activity from unique DRM clients of Domicile's
Chromium GPU process, not total CPU or whole-GPU utilization. RAPL watts cover
the processor package, not wall power or the monitor. Temperature and RPM are
device-specific lagging outcomes; the software regression metrics should be
matched-workload render activity, package power and eventually damage/frame cost.
Missing sensors remain unavailable, never zero. A comparison of two different
labels or layouts is diagnostic, not proof of a regression. This passive sampler
does not record frame latency, damaged area or optical input-to-photon latency.
Those require an owning-layer trace or a controlled upstream benchmark.

Historical observations (project dotfiles T-156, Nov 14–22, 2026): the Nov 12
build sustained 45–55% Domicile render activity and 11–13.5 W with fan noise.
After the Nov 19 update, a truly static desktop reached 0%, 3.5–4 W and fan off;
one animated 5K terminal measured 16–20%, about 7.5 W and fan cycling. On Nov 22,
two active Codex terminals on separate displays measured about 31.7%, 10.24 W,
61–63°C and 2900 RPM. These are different observed workloads, not a controlled
version-by-version benchmark or proof of an uptime leak.
