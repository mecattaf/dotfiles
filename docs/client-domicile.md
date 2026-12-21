# Zenbook desktop

Start with [the client](../hosts/client/default.nix), [launcher](../modules/domicile.nix) and [seed preferences](../home/dot_config/domicile/domicile.json). On `client` inspect the regular file `~/.config/domicile/domicile.json`. Home Manager seeds it once. Preserve local edits and writable preferences. Saving can immediately change the live session.

## The shell

Domicile owns the session. Imagine ships independently under `~/.local/share/imagine-shell/releases/<rev>`. Inspect the resolved `current` symlink and the loaded shell separately. Build Imagine on Strix. Only during an agreed live test, load the explicit release directory with `domicile load-shell`. Change `current` after that release passes on the desk. Keep the prior directory for rollback. Manganese is the stock fallback. `domicile-recover rescue` changes the session.

## Diagnose input

Use `domicile status --json` and the journal first. Never blank, suspend or reload a working desktop to reproduce a fault. Isolate synthetic tests on the target. For a supervised Shift+F10 / F10 trial time screen return, pointer movement, first unassisted letter and first click separately. Compare the same engine with both shells. A headless test cannot establish physical wake latency. Check `domicile-config`.

Keep speech input and dictation disabled, including [optional AirPods support](../home/pods-linux.nix). Preserve the distinction between local clipboard history and any NAS copy. For appearance, inspect `theme list`, [rendered fragments](../home/theme.nix) and the [switch command](../home/dot_local/bin/theme). The symlink change needs the application reload hooks.
