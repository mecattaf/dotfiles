# Preserve terminal sessions

Check [unit policy](../home/herdr-core.nix), [transport](../modules/herdr-core.nix) and [station selection](../home/dot_local/bin/hc-station). On NAS, inspect `systemctl --user list-units 'hc-*'` first. With a running core, use `/etc/profiles/per-user/tom/bin/herdr-core server status --json`. Compare station identity, terminal ID and the remote SSH path before opening another terminal. Neovim runs in the pane.

- Keep `X-SwitchMethod=keep-old`. It protects an active unit. An inactive unit wanted by an active target can still start during a switch. Inspect actual activation actions.
- Do not start a live core from a harness environment. It could inherit tokens. Avoid commands that autostart one. Keep the Nix pin and existing holder. Check [Kitty compatibility](kitty-updates.md) when changing the client. Never wrap `serve` in a restart loop, replace the binary via self-update or restart the user manager.
- Only a person in a plain SSH shell outside hc runs `hc-restart-clean` for a planned upgrade. Keep old store paths until their holders drain. Stopping the server ends programs.
- Test attachment and reconnection with `hc-core` and `hc-station`. Run manual runtime tests through `~/.local/bin/runtime-test -- …` on the target. Never clean the live runtime tree.
