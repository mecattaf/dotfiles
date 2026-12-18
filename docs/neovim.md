# Neovim in the Herdr pane

Fish `vi` is `command nvim $argv`
([`vi.fish`](../home/dot_config/fish/functions/vi.fish)). Neovim runs on the
NAS in the hc (Herdr) terminal of the shell that started it, and hc keeps it,
unsaved buffers included, across a lost viewer like any other program. The
seat's Kitty is only the viewer.

## Copy

In an hc terminal (`HC_TERMINAL_ID`) Neovim takes the `osc52-copy-only`
provider in [`options.lua`](../home/dot_config/nvim/lua/options.lua): yanks and
deletes go to the seat's clipboard over OSC52, and `p` reads the provider's
own cache. A whole-line yank is sent without its final newline, so `yy` pastes
into a browser or a prompt without an extra empty line, while `yy` then `p`
still puts whole lines. Kitty applies an OSC52 write only while its window is
focused. Neovim does not read the seat's clipboard; paste it with Kitty.

## Status

[`program_status.lua`](../home/dot_local/bin/nvim-lua/program_status.lua)
reports `state=idle:app=nvim` over OSC 7501 when Neovim's UI attaches or
resumes, and clears it on suspend and on exit. `domicile-terminal
--list-views` then gives `nvim` as the terminal's `agent`. It reports only
when fish started Neovim, so an agent's prompt editor (Claude Code's Ctrl+G)
leaves the agent's record alone. hc clears the record itself once fish is back
in the foreground, also after a kill.

As after Claude Code, the terminal then counts as reporting for good
(hc 0.1.23): an agent's `hc send` into it arrives wrapped in `<hc from=...>`
tags, which fish rejects, and `hc interrupt` presses Esc instead of Ctrl+C.

## Images

hc passes Kitty graphics to its viewers and returns the viewer's replies, but
its PTY reports no pixel size, and the seat's Kitty cannot open a NAS file
path. In an hc terminal,
[`kitty_image_remote.lua`](../home/dot_local/bin/nvim-lua/kitty_image_remote.lua)
sits under image.nvim: it sends the image bytes directly, asks the seat's
Kitty for its exact cell size (a query agency-kitty's watcher adds), places
images by cell, and sends them again on focus-in and resize, because hc does
not replay images to a newly attached viewer. Without a Kitty that answers,
it warns after 1.5 s and shows no images.

The adapter checks the hashes of the image.nvim 1.5.1 files it wraps. A
changed image.nvim fails with an explicit error until the adapter is checked
against it. `kitten icat` does not work in an hc terminal: it reads a 0x0
window.

## Kitty from Neovim

Ctrl+B is Neovim's own `NvimTreeFocus` mapping; no Kitty mapping takes it in
an hc terminal window. In an Agency Kitty session window,
[`kitty_editor.lua`](../home/dot_local/bin/nvim-lua/kitty_editor.lua) sets the
window's `nvim` user variable so that Kitty's Ctrl+B sidebar passes the key
on. Kitty remote control from Neovim (the `<leader>kw`, `<leader>kg` and
`<leader>ko` windows, zen-mode's font size) needs `KITTY_LISTEN_ON`, which
only a local Kitty sets, so an hc terminal skips it.
