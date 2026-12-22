# Preserve terminal sessions

Check [unit policy](../home/herdr-core.nix), [transport](../modules/herdr-core.nix) and [station selection](../home/dot_local/bin/hc-station). On NAS, inspect `systemctl --user list-units 'hc-*'` first. With a running core, use `/etc/profiles/per-user/tom/bin/herdr-core server status --json`. Compare station identity, terminal ID and the remote SSH path before opening another terminal. Neovim runs in the pane.

- Keep `X-SwitchMethod=keep-old`. It protects an active unit. An inactive unit wanted by an active target can still start during a switch. Inspect actual activation actions.
- Do not start a live core from a harness environment. It could inherit tokens. Avoid commands that autostart one. Keep the Nix pin and existing holder. Check [Kitty compatibility](kitty-updates.md) when changing the client. Never wrap `serve` in a restart loop, replace the binary via self-update or restart the user manager.
- Only a person in a plain SSH shell outside hc runs `hc-restart-clean` for a planned upgrade. Keep old store paths until their holders drain. Stopping the server ends programs.
- Test attachment and reconnection with `hc-core` and `hc-station`. Run manual runtime tests through `~/.local/bin/runtime-test -- …` on the target. Never clean the live runtime tree.

## Terminal icons

For a fixed-provider launch, pass `--label domicile.provider=groq` to `herdr-core run` before the command, replacing `groq` with the public provider ID from [dsh](../pkgs/dsh/config.nix) or [seats](../home/dot_local/bin/seats). This label only affects display. It cannot select a route. Omit it for an interactive shell that can change providers. Never include a key, account or prompt.

On the client, `domicile-terminal --list-views` returns the optional provider separately from the reported program. Imagine can use a recognized provider mark, then the program mark, then Kitty. Mod+Ctrl+Shift+Enter opens the picker. It starts with terminals without a local window. Toggle the filter to show all.

## Scrollback

Kitty's scrollback holds what reached the window: the last 2000 lines of NAS history at attach, then live output. Ctrl+Shift+H opens it in kitty-scrollback.nvim on the Zenbook. Under a full-screen program, Ctrl+Shift+Alt+H opens the main screen beneath it instead. The NAS keeps more of a shell's history: `herdr-core read nas/<terminal> --lines N | nvim -R -`.

Claude Code's fullscreen renderer keeps only the visible messages, so no terminal layer holds the rest of the conversation. Inside Claude, PgUp and Ctrl+Home scroll the whole conversation, and Ctrl+O, then `/` searches it. In that transcript view, `v` opens the conversation in Neovim on the NAS, where yanks reach the Zenbook clipboard. Or `[` prints it into the scrollback: press Ctrl+Shift+H before leaving with Esc, which returns Claude to its own screen. A long `[` dump can reach Kitty incomplete, because hc repaints a viewer more than 4 MiB behind. The JSONL transcript under `journal/YYYY/MM/DD/chats/` records what the agent did. Read it only.
