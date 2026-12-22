# Zenbook desktop

Start with [the client](../hosts/client/default.nix), [launcher](../modules/domicile.nix) and [seed preferences](../home/dot_config/domicile/domicile.json). On `client` inspect the regular file `~/.config/domicile/domicile.json`. Home Manager seeds it once. Preserve local edits and writable preferences. Saving can immediately change the live session.

## The shell

Domicile owns the session. Imagine ships independently under `~/.local/share/imagine-shell/releases/<rev>`. Inspect the resolved `current` symlink and the loaded shell separately. Build Imagine on Strix. Only during an agreed live test, load the explicit release directory with `domicile load-shell`. Change `current` after that release passes on the desk. Keep the prior directory for rollback. Manganese is the stock fallback. `domicile-recover rescue` changes the session.
Keep the planned Cordis shell and its plugins independently releasable. Nix owns the desktop launcher. Check compatibility with the NAS core before promoting a shell release.

## Diagnose input

Use `domicile status --json` and the journal first. Never blank, suspend or reload a working desktop to reproduce a fault. Isolate synthetic tests on the target. For a supervised Shift+F10 / F10 trial time screen return, pointer movement, first unassisted letter and first click separately. Compare the same engine with both shells. A headless test cannot establish physical wake latency. Check `domicile-config`.

Speech input is off by default, opt-in and manual: [AirPods and dictation](client-airpods.md) installs it only when `myAirpods.dictation.enable` is set, and starts nothing. Keep wake listeners, hotkeys and the draft [pods-linux service](../home/pods-linux.nix) off. Preserve the distinction between local clipboard history and any NAS copy. For appearance, inspect `theme list`, [rendered fragments](../home/theme.nix) and the [switch command](../home/dot_local/bin/theme). The symlink change needs the application reload hooks.

## Reproduce on Strix

Only `client` has the `seat` role. On the coordinator, check free space per [fleet](fleet.md) and build `nix build .#domicile-test -o ../kit` from the staged checkout. This uses the client’s exact Domicile package, Kitty, Wayland clipboard tools and D-Bus without installing a desktop. For a different build, substitute its package in a temporary checkout.

Run the test driver through `~/.local/bin/runtime-test -- ../kit/bin/dbus-run-session -- python3 …` on Strix. Use a temporary home and XDG directories, put the kit’s `bin` on PATH and start `OZONE=headless domicile ../kit/libexec/domicile/shells/manganese/shell.js --config <temporary-config>` or supply the Imagine bundle. Use the private socket. Keep each `domicile monitor <name> 1440x900` process and its stdin open. Check input in a real client window across `sleep-displays` and `wake-displays`.

For a candidate generation, point `dbus-run-session --config-file` at its `etc/dbus-1/session.conf`. Use matching Mesa libraries and EGL vendor metadata for the test client. Use `runtime-test --allow-render-node /dev/dri/renderD128 -- …` for accelerated rendering when idle. Test seat services such as screen sharing in a disposable guest. Physical panel wake still needs the Zenbook.
