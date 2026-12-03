# Native Nvim → Kitty → client clipboard

2026-12-03. Dedicated follow-up to the disconnect qualification. No repo edits, Zenbook contact, real desktop clipboard write, compositor test or activation. Runtime probes used Strix, runtime-test, private HOME/XDG directories, disposable SSH keys and raw synthetic PTYs.

## Result

The proposed native route has the correct clipboard seam. **The NAS Nvim process is `NVIM_APPNAME=nvim-remote`; PR818's options recognize it, choose `osc52-copy-only` and set `clipboard=unnamedplus`.** In a real native connection through Kitten0.50 and private OpenSSH, ordinary `yy` and `dd` produced an OSC52 `c` write in the local UI's terminal output, containing exactly the selected/deleted text plus its newline. The data did not go through hc or a NAS desktop clipboard helper.

The path is:

NAS Nvim register `+` → `nvim_ui_send` native UI event → local Nvim TUI stdout → OSC52 → local Kitty's clipboard handler → client Wayland clipboard selection → Domicile's clipboard-history watcher.

The test proves the path through the **local TUI output**. Source inspection establishes the expected Kitty/Wayland/Domicile continuation; physical acceptance into the Zenbook history remains a later authorized deployment check. No remote protocol test alone proves the compositor recorded an entry.

## Measured native transport receipt

Actual Nvim0.13 pin8cf5599, Kitten0.50.0, private OpenSSH, exact candidate native adapter/options, no full managed plugins:

| Check | Result |
| --- | --- |
| Actual remote appname | `nvim-remote` |
| Actual remote provider | `osc52-copy-only` |
| Actual clipboard option | `unnamedplus` |
| `yy` | OSC52;c write in local TUI output; exact text `ACKNOWLEDGED-REMOTE ORIGINAL\n` |
| `dd` | Same OSC52;c write; line deleted from remote buffer |
| `p` after that delete | Restored cached server-side text; zero OSC52 read queries |
| Observed cached-put completion | 6.87 ms in one private loopback run; not a Wi-Fi/display benchmark |

Because `unnamedplus` redirects ordinary unnamed-register operations to `+`, a normal deletion also updates the client clipboard. It is not necessary to type `"+y` for every copy. The explicit `"_` black-hole register remains the native way to avoid changing that register for a particular delete.

The initial paste assertion expected a one-line buffer after deleting the only line and pressing `p`; Nvim produced an initial empty line followed by the pasted line. A separate exact-pin control reproduced that same result with the internal register and clipboard disabled, so it was a fixture expectation, not a custom-provider defect. The final fixture retains that actual result and restores the synthetic buffer before the remaining disconnect cases. No implementation was changed to satisfy the test.

## Paste has two different meanings here

**Nvim `p` / `"+p` uses this Nvim process's copy cache.** It does not retrieve the latest clipboard text from Chrome, another Nvim instance or a restored history entry. That is deliberate in the existing copy-only provider. Its purpose is instant ordinary yank→put without an OSC52 read prompt or the bundled provider's 1s+9s wait. An empty cache before the editor has copied anything is not access to the client's system clipboard.

**Kitty's normal user paste action reads the local clipboard and sends bracketed paste to the foreground native UI.** It is the appropriate way to paste the latest client clipboard/history selection into the editor while keeping remote-read confirmation intact. Pinned Nvim TUI code parses `ESC[200~` / `ESC[201~` and sends native `nvim_paste` RPC events; this does not depend on hc or the provider's paste callback. A dedicated real-native probe delivered `CLIENT-CLIPBOARD-PASTE` from bracketed terminal input into the remote buffer in 3.48 ms in one private loopback run, with zero OSC52 read queries. That measures the synthetic transport path only; the clipboard was not read from a real desktop.

A further private probe called Nvim's unmodified bundled OSC52 paste function on the remote server and answered its query with a synthetic raw-PTY terminal response. The expected fake clipboard text returned over native RPC after one query in 35.58 ms. Thus native remote transport **can carry clipboard reads**; the old hc inability to answer reads does not apply to this route. This test supplied the response immediately and did not emulate a real permission dialog. Choosing the copy-only cache remains a paste-UX decision: switching to bundled reads is possible, but with the selected Kitty policy it can prompt and wait rather than preserving current cache-only behavior. No such configuration change was made.

Kitty's existing Ctrl+Shift+V default is distinct from terminal Ctrl+V. The current special Ctrl+V image helper is conditioned on Kitty user variable `hc_addr` and belongs to hc windows. The future separate native-Nvim OS-window integration must keep that identity scoped correctly; no evidence here shows a fresh OS window inherits it, and no global shortcut change is proposed.

## Kitty0.50 features and what they actually add

The existing configuration explicitly allows clipboard/primary **writes** and asks about application-initiated **reads**:

```conf
copy_on_select clipboard
clipboard_control write-clipboard write-primary read-clipboard-ask read-primary-ask
```

Keep this policy. Ordinary Nvim copy/delete emits a write and does not need a read permission prompt. User-triggered Kitty paste is a local action; it does not require globally permitting remote clipboard reads. `copy_on_select clipboard` is a second, independent path: selecting terminal text writes the client clipboard directly.

Kitty0.50 can use the richer OSC5522 protocol for arbitrary MIME types. `kitten clipboard` can read/write text or images over a terminal connection. Its `--human-name` plus `--password` support lets a user grant one application's repeated reads for that terminal session without changing the global policy. User-triggered MIME-aware paste events can carry one-time permission for the chosen paste. These are useful future tools for image/file paste helpers and deliberate application integrations; they are not a persistent history or clipboard synchronization engine.

**The current native Nvim provider still emits OSC52.** Merely upgrading Kitty does not convert it to OSC5522 or install MIME-aware image paste. Replacing the simple copy provider with `kitten clipboard` subprocesses is not justified for normal text yanks; it would add process/protocol complexity while the native write already works. The current `img-clip` path is a separate plugin feature, outside this text-only proof and the deferred broad cleanup.

Kitty also supplies paste filtering/confirmation. The default `paste_actions quote-urls-at-prompt,confirm` quotes URLs at a detected shell prompt and confirms pasted terminal control codes. When the editor advertises bracketed-paste mode, ordinary newlines alone do not trigger this confirmation; a legacy non-bracketed target can also prompt for multiline input. Optional `confirm-if-large` starts above16KiB and a custom filter is available. The fleet has no override requiring a new blanket filter in this pass. Bracketed paste protects editor insertion semantics rather than executing pasted text as typed terminal shortcuts.

## History capture and focus caveat

Domicile's checked clipboard documentation says it reads new clipboard selections and can expose them through standard data-control protocols. Its current in-memory history is bounded: 32 remembered entries, 1MiB text, 32MiB image and 128MiB total. Thus a successful ordinary Kitty OSC52 copy should appear just like another local application's copy. Restoring a retained entry should set a new client selection; Kitty's user paste then uses it. Durable local storage and eventual NAS replication remain the separate clipboard lane; no SQLite synchronization or polling client was added here.

The existing Kitty/Nvim comments say OSC52 writes are accepted only while the window is focused. **That is too categorical as a Kitty0.50 implementation claim.** Its clipboard request manager has no explicit focus predicate for legacy writes; it commits permitted text/plain data to the system clipboard. The Wayland backend uses the current input serial, and compositor focus/selection rules can still determine acceptance. We did not test a real Wayland seat, so the precise focused/unfocused behavior must be checked later rather than repeated as a newly proven Kitty restriction. This does not invalidate the focused editing path tested through the local TUI.

The old current-config hc marker mismatch is separate: installed remote Nvim recognizes HERDR_ENV/SSH_TTY/DSH_EDITOR_ROOT, while hc shells carry HC_TERMINAL_ID. Earlier journal/audit receipts show the delete-to-clipboard complaint predates the December Domicile update. Native `NVIM_APPNAME=nvim-remote` removes that ambiguity for the selected future editor route; it does not retroactively activate a repair in current Nvim sessions.

## Evidence and primary sources

- `/tmp/dotfiles-followup-20261203/nvim-native-clipboard-results.json`: full native transport+clipboard receipt, private root `/tmp/nd-gqcshjp1`, remote PID123 retained through the later disconnect cases.
- `/tmp/dotfiles-followup-20261203/nvim-clipboard-probe.py`: actual native RPC→PTY fixture.
- `/tmp/dotfiles-followup-20261203/nvim-bracketed-paste-probe.py` and `nvim-bracketed-paste-results.json`: direct terminal paste qualification, private root `/tmp/nd-ooi1f74t`.
- `/tmp/dotfiles-followup-20261203/nvim-synthetic-clipboard-read-probe.py` and `nvim-synthetic-clipboard-read-results.json`: one successful native OSC52 read with fake terminal response; private root `/tmp/nd-h4v98z7d`.
- `/tmp/dotfiles-followup-20261203/nvim-cached-paste-baseline.lua` and `nvim-cached-paste-baseline-results.json`: control for ordinary linewise-put behavior.
- `/tmp/dotfiles-followup-20261203/nvim-disconnect.md`: persistence contract, binary paths and private SSH test setup.
- [Pinned Nvim OSC52 implementation](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/runtime/lua/vim/ui/clipboard/osc52.lua): native UI send and clipboard-read wait.
- [Pinned Nvim TUI input](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/src/nvim/tui/input.c): bracketed paste becomes nvim_paste RPC.
- [Kitty0.50 clipboard handler](https://github.com/kovidgoyal/kitty/blob/v0.50.0/kitty/clipboard.py): OSC52/OSC5522, permissions and selection MIME data.
- [Kitty0.50 Wayland selection backend](https://github.com/kovidgoyal/kitty/blob/v0.50.0/glfw/wl_window.c): clipboard source and input serial.
- [Kitty clipboard kitten](https://sw.kovidgoyal.net/kitty/kittens/clipboard/), [clipboard protocol](https://sw.kovidgoyal.net/kitty/clipboard/), [clipboard/paste configuration](https://sw.kovidgoyal.net/kitty/conf/): current documented controls. Features were also checked in the exact0.50 source, not presumed available from rolling docs alone.
- Domicile checked source: `/tmp/domicile-candidate-20261202/shells/manganese/clipboard/docs/CLIPBOARD.md:27`, `/tmp/domicile-candidate-20261202/platform/core/host/src/clipboard.rs:13`, as qualified by the clipboard lane in `/tmp/dotfiles-followup-20261203/clipboard-offline-sync.md`.
