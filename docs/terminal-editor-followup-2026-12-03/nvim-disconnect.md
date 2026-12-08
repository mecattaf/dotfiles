# Native Neovim remote: disconnect and unsaved-work qualification

2026-12-03. Read-only qualification on strix-coordinator; no Zenbook contact or activation, no live NAS editor/core restarted. This is the dedicated disconnect lane of the dotfiles follow-up.

## What Tom can rely on

**Text already visible inside the native Nvim editing buffer has reached the NAS editor. In the tested setup, both a named unsaved file and an unnamed draft survived a broken connection, a fresh client runtime, a killed local UI and reconnection to the same NAS editor process.** Saving the source file was not required.

The local terminal UI receives the NAS editor's redraw events. It does not maintain a separate local editable copy. Explicit measurement confirmed that, with the link gated, the local PTY had echo disabled and produced **zero new output bytes** when test text was typed. A positive control found the acknowledged and resumed strings in the 22,736-byte terminal capture, while the discarded string was absent. Those unseen keys had not reached the NAS. Restoring the same TCP connection delivered queued input; destroying that connection discarded it. Thus the useful distinction is **visible unsaved work survives a client disconnect; typing into a frozen display is not offline editing**. This does not promise that arbitrary undisplayed keystrokes can be reconstructed.

A client disconnect and a NAS crash have different recovery paths. The former retains the live NAS Nvim process and buffers. Native swap files provide a second, crash-recovery path: a separate private test killed Nvim after 650 ms idle and recovered both named and unnamed unsaved content, with no `:write` or manual `:preserve`. A rebooted client does not need to own those files. The NAS's persistent state directory must remain on persistent storage.

**Kitten SSH is usable for this native Nvim route.** Actual Kitten 0.50.0 invoked real OpenSSH through Nvim's upstream SSH runner in the successful tests. Ordinary Nvim editing remains independent of Herdr Core; local Nvim for Kitty scrollback remains a local editor.

## Exact tested components and scope

- Nvim `v0.13.0-nightly+8cf5599`, source commit `8cf55994e9803afcf0739339cfbd365f2db8810d`.
- Binary `/nix/store/b5ns7hrwg25il4h4k695snjqnl63v381-neovim-unwrapped-0.13.0-nightly+8cf5599/bin/nvim`.
- Actual Kitten 0.50.0: `/nix/store/d4c7gcs7l49ynb4p45kf173hj6zik8gf-kitty-0.50.0/bin/kitten`.
- Actual private OpenSSH daemon, disposable Ed25519 host/client keys and pinned private known_hosts. No real credentials or agent forwarding.
- Native SSH bootstrap/config copy, Unix-socket forwarding, discovery and relink. Exact PR818 native adapter/options archived at `/tmp/dotfiles-efficiency-audit-20261203/native-source`.
- Local UI was a real PTY with terminal-protocol replies; remote editor and client used private HOME/XDG directories. A private gated TCP proxy simulated a stalled link and reset. The fixture never changed host networking.
- All runtime tests ran through `fleet-exec strix-coordinator` and target-side `/home/tom/.local/bin/runtime-test`, with private PID/IPC and `/run/user` trees. Fixture verified PID1 was bwrap and no real user-manager socket was visible.
- Nvim was already installed on both private sides. Download fallback was not needed; a curl stub would fail an accidental download attempt.

This qualifies native editor lifetime, buffer retention, swap recovery and the actual Kitten/OpenSSH transport combination. It does **not** measure physical Wi-Fi/Tailscale latency, graphical Kitty rendering, a full plugin startup, or Domicile switching. It does not test a real NAS crash, filesystem failure or power failure. Strix's private `/tmp` fixture storage is a test location, not the proposed production swap location.

## Measured receipts

The main run retained remote PID120; the follow-up visible-input run retained PID127. PIDs are private namespace identifiers. Every reconnect selected the same running editor; the source file remained `REMOTE ORIGINAL\n` throughout.

| Scenario | Named modified file | Unnamed modified draft | Result |
| --- | --- | --- | --- |
| Acknowledged input, no save | `ACKNOWLEDGED-REMOTE ORIGINAL` | `UNNAMED-DRAFT` | Both modified |
| Short network gate closed, type `RESUMED-` | Unchanged until gate opens | Retained | PTY echo=false, 0 output bytes during stall |
| Resume same connection | `RESUMED-ACKNOWLEDGED-REMOTE ORIGINAL` | Retained | Same remote PID; queued input arrives |
| Gate closed, type `UNACKNOWLEDGED-`, destroy both TCP endpoints and own SSH master | Previously acknowledged text retained | Retained | PTY echo=false, 0 output bytes during stall; unseen text absent |
| Reconnect from fresh client runtime | Retained, still unsaved | Retained, still unsaved | Same remote PID; one UI attached |
| SIGKILL local UI process | Retained, still unsaved | Retained, still unsaved | Same remote PID; zero UIs |
| Reconnect another local UI | Retained, still unsaved | Retained, still unsaved | Same remote PID; one UI |

Crash-recovery test, independent of the SSH fixture:

| Item | Measurement |
| --- | --- |
| Input | Named two-line edit and unnamed two-line draft, via real `nvim_input` |
| Native options | swapfile=true; updatecount=200; updatetime=100 ms |
| Idle before SIGKILL | 650 ms |
| Named swap | 12,288 bytes |
| Unnamed swap | 12,288 bytes |
| Explicit preserve/save | Neither used |
| `nvim -r named.txt` | Exit0; exact named unsaved content recovered |
| `nvim -r /path/to/unnamed.swp` | Exit0; exact unnamed draft recovered |
| Original named file | Unchanged |

This is one controlled recovery sample, not a guarantee of zero loss under every crash timing. Swap updates follow native character/idle thresholds; input still pending at a crash can fall outside the last swap update. Native `undofile` records undo history for written files and does not replace swap for unsaved text.

## Minimal native configuration to retain

Use the existing pinned native route rather than another editor daemon, terminal holder or synchronization framework:

1. Run the same Nix-packaged Nvim version on client and NAS. Let native `:connect ssh://nas` own SSH RPC, bootstrap and reconnect. Keep the existing guard that rejects an incompatible remote version instead of downloading an unmanaged binary on NixOS.
2. Select Kitten only at the SSH command entrypoint: the pin exposes `require('vim.net._ssh').ssh_cmd = { 'kitten', 'ssh' }`. The existing adapter asserts the hook's expected shape. This is an internal hook tied to the exact pin, not a stable public configuration API; requalify it on a Nvim update.
3. Keep the actual remote UI detachable. Official help documents `silent detach!` / `nvim_chan_set(ui.chan, {detach=true})`. The adapter scopes this to native remote UIs and their future UIEnter events; do not make every local scrollback editor persistent. A disposable connection bootstrap must remain disposable so it does not create an empty retained editor each time.
4. Store native swap in the NAS editor's persistent `stdpath('state') .. '/swap'`, mode0700, with `directory = swap_dir .. '//'`, `swapfile=true`. Existing updatetime100 ms worked; updatecount remains native default200. Keep `undofile` for its separate saved-file undo role. These controls do not write source files automatically.
5. Reopen through the existing per-directory native identity/discovery path so the request selects the retained modified buffer. Do not force-reload files or silently start a replacement editor while the retained one is alive. Native `:connect` within the remote session can also list/select existing peer editors.
6. Use a separate Kitty OS window for the native UI when wiring Domicile warm switching. The newest user direction supersedes the older overlay implementation. A PTY UI/process is independently disposable; actual Domicile surface grouping remains a separate qualification step.

Kitten's `-T` and `-G` modes take its OpenSSH passthrough. This is compatible with upstream Nvim's non-PTY RPC connection, but it does not claim the interactive kitten bootstrap's terminal/file-copy conveniences or a typing-latency improvement. Nvim still needs SSH here because its native SSH protocol is built on SSH remote command execution and Unix forwarding; Tailscale supplies reachability but is not a replacement for that protocol. The selected Herdr Core machine route also uses upstream's SSH `-T` connection: hc owns that connection, instead of an extra outer interactive SSH/PTy session running remote `hc attach`. A custom `--via` duplex transport is possible but was not selected; this report does not propose a standalone hc TCP listener or another transport bridge.

## Recovery behavior to explain in the eventual user-facing setup

- Short outage: the existing view freezes; when the existing connection recovers, the view and queued input may resume. Do not represent the view as an offline editor.
- Broken UI/connection or restarted client: reopen the same native project/file route; it reconnects to the retained NAS editor, including named and unnamed unsaved buffers. An explicit `:detach` leaves that editor running. An explicit `:qall` ends it and is a different action.
- NAS Nvim crash/reboot: use native swap recovery (`nvim -r` lists candidates, `nvim -r path` recovers a named file; unnamed swaps can be supplied explicitly). Inspect recovered content and save it deliberately. Persistent swap is backup, not automatic source-file writes.
- Native SSH currently sets ServerAliveInterval15. This run used short stalls and deliberate resets; it did not measure the time until a long physical blackhole is declared dead. A stale UI is therefore possible before reconnect, and no automatic new UI/retry loop was added.
- Native input/rendering is remote. If the desired future behavior is **continue composing while fully offline**, native RPC alone cannot provide it. That is a stronger requirement than preserving visible work across a disconnect and requires a separate decision.

## External-editor exception and current Nvim limits

The sibling handoff lane verified Codex0.169 and Claude2.1.331 wait for their external-editor process to exit and then read/unlink a temporary file. An asynchronous `vi` launch cannot become a global EDITOR/VISUAL replacement. Detaching a native UI or retaining a dirty buffer is not equivalent to saving that temporary file and signalling completion. Keeping plain `EDITOR=nvim` inside hc for these explicit draft-editing interactions is the simplest scoped exception allowed by Tom's latest message. A direct native UI draft editor would need an explicit save/finish barrier and retained recovery file, and is not implemented in this pass.

At this exact Nvim pin, `runtime/doc/remote.txt` explicitly lists `--remote-wait`, `--remote-wait-silent`, `--remote-tab-wait` and `--remote-tab-wait-silent` as not yet supported. There is no native remote-wait flag that removes that completion problem.

Broad plugin cleanup remains deferred. The preceding isolated audit also found Nvim0.13 native `autoread` uses per-buffer OS watchers: a nested loaded file updated in 102.85 ms with the native 100 ms debounce, while modified local text was preserved. This can replace much of the custom initial-directory watcher; delete/recreate still needed an explicit focus/checktime fallback in that fixture. See `/tmp/dotfiles-efficiency-audit-20261203/nvim-technical.md` and its native-autoread receipts. No watcher/plugin code was changed here.

The other narrow replacements already established in the preceding audit are native `:connect`/native peer discovery for custom remote session plumbing, native detachable UIs for a terminal holder, and native swap for a custom unsaved-buffer persistence framework. This run makes no new claim that an explorer plugin is replaceable while preserving Ctrl+B behavior; Nvim's bundled netrw would need deliberate configuration because the current options disable it.

## Reproduction and evidence files

Commands used, on the NAS only as the orchestration origin:

```sh
fleet-exec strix-coordinator --cwd /tmp/dotfiles-followup-20261203 -- \
  /home/tom/.local/bin/runtime-test -- \
  python3 /tmp/dotfiles-followup-20261203/nvim-disconnect-probe.py

fleet-exec strix-coordinator --cwd /tmp/dotfiles-followup-20261203 -- \
  /home/tom/.local/bin/runtime-test -- \
  python3 /tmp/dotfiles-followup-20261203/nvim-visible-input-probe.py

fleet-exec strix-coordinator --cwd /tmp/dotfiles-followup-20261203 -- \
  /home/tom/.local/bin/runtime-test -- \
  python3 /tmp/dotfiles-followup-20261203/nvim-autoswap-probe.py
```

Copied non-secret receipts on NAS:

- `/tmp/dotfiles-followup-20261203/nvim-disconnect-results.json`
- `/tmp/dotfiles-followup-20261203/nvim-visible-input-results.json`
- `/tmp/dotfiles-followup-20261203/nvim-visible-screen-results.json`
- `/tmp/dotfiles-followup-20261203/nvim-disconnect-client-commands.jsonl`
- `/tmp/dotfiles-followup-20261203/nvim-autoswap-results.json`
- `/tmp/dotfiles-followup-20261203/named-recovery.log`
- `/tmp/dotfiles-followup-20261203/unnamed-recovery.log`
- The three probe source files alongside this report.

Passing private roots on Strix are `/tmp/nd-u62udo12`, `/tmp/nd-wgmv53ty`, `/tmp/nvim-autoswap-uyaqm7nl`. Private disposable SSH keys remain only inside those test roots; do not indiscriminately archive these directories. Namespace exit and fixture cleanup ended the private remote Nvim, UI, SSH daemon and proxy. No cleanup restarted live services.

## Fixture failures retained, not hidden

Development runs exposed fixture errors before the passing runs:

- Proxy port was referenced before assignment in the initial generated fixture; corrected initialization order.
- An early unnamed-buffer assertion selected the initial empty buffer rather than the actual modified draft; corrected to retain the draft's real buffer id.
- A deliberately long temporary cache path exceeded the native Unix ControlPath limit. Upstream disabled multiplexing as designed; the fixture shortened its own root prefix. This is a useful reason to avoid artificially deep XDG cache paths, not evidence that the current fleet path is broken.
- Killing only the SSH sender then reopening the proxy allowed TCP bytes already queued to reach the remote. The final loss case destroys both private endpoints while gated before reconnect. This distinguishes a transient stall from actual loss; it is not Nvim losing acknowledged text.

Failed roots were not scrubbed to manufacture a clean result. No unexpected service failure or coredump was observed by these completed fixtures.

## Primary-source anchors

- [Pinned native SSH help and detachable UI semantics](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/runtime/doc/gui.txt): `:detach`, `:detach!`, native SSH retention after activity and peer reconnect.
- [Pinned native SSH implementation](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/runtime/lua/vim/net/_ssh.lua): detached server launch, non-PTY transport, no-activity bootstrap cleanup, SSH arguments and runner hook.
- [Pinned native recovery help](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/runtime/doc/recover.txt): native swap intervals and recovery.
- [Pinned remote command flags](https://github.com/neovim/neovim/blob/8cf55994e9803afcf0739339cfbd365f2db8810d/runtime/doc/remote.txt): remote-wait flags not yet supported.
- [Kitty SSH kitten](https://sw.kovidgoyal.net/kitty/kittens/ssh/): native SSH kitten usage; actual compatibility here is established by the private runtime receipt rather than inferred from the documentation alone.

Earlier real-OpenSSH proof also exists in the Nov26 journal at `herdr-core-ux/native-nvim-abrupt-drop-results.json`; the present tests add unnamed drafts, stalled-input semantics, raw-PTY visibility and automatic swap recovery.
