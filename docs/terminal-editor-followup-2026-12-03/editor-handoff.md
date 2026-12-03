# Native editor handoff and Domicile warm switching — 3 December 2026

Read-only research. No project CLI, agency implementation audit, Zenbook connection, live harness input, live clipboard access, compositor launch, service restart or deployment. Ordinary scratch evidence lives beside this report. Source inspection established the external-editor contract; no synthetic test that merely repeats spawn/wait behavior was needed. The separate Neovim lane owns isolated Strix disconnect/recovery measurements.

## The findings that change the proposal

1. **The remembered Claude freeze was real and remains explainable today.** The installed Claude Code 2.1.331 still launches its native prompt editor synchronously. An unrecognized editor command also gets an alternate-screen handoff, which hides the chat. Moving Neovim into another Kitty window cannot remove that process wait. A desktop toggle controls which window is visible; it cannot make a harness that is waiting for its editor interactive.
2. **Do not assign the asynchronous native `vi` launcher to EDITOR/VISUAL.** Exact Codex 0.169.0 source and the installed Claude bundle both read the prompt file after the editor command returns, then remove that temporary file. PR818 intentionally returns after local UI launch acknowledgement. Using it directly as the external editor would cause early readback and potential lost edits. Neovim UI detachment is also not a save/finish acknowledgement.
3. **A simple Nvim-in-hc exception is justified for native harness prompt editing.** Ordinary file editing still uses a direct native Nvim UI in its own Kitty window. The owning harness's Ctrl+G transaction can keep using `EDITOR=nvim` in its NAS PTY. This preserves its paste/attachment bookkeeping and avoids adding a prompt scraping/delivery system. It does pause that TUI while editing. For Claude, composing during an active response deserves particular care because the synchronous implementation also blocks the JS event loop.
4. **A former custom feature is now native.** Claude's `/config` option “Show last response in external editor” includes the previous response as commented context and removes it on return. Both current official documentation and installed 2.1.331 confirm it. This directly addresses Tom's July15 request without reinstating annex code.
5. **Domicile-side warm switching has native building blocks, but the editor needs its own OS window.** PR818's earlier Kitty overlay is one native client surface with its underlying terminal. Domicile cannot switch those two independently. Latest user preference therefore calls for a separate Kitty OS window for the direct remote UI, associated with the shell's context and kept alive when hidden. This supersedes the older overlay preference, without changing native Nvim's transport or NAS process ownership.

## Primary lineage: what was actually selected

The original human prompt history is [July6-started Claude history](/home/tom/notes/journal/2026/07/06/chats/claude/history.jsonl:566). These are original `display` entries, not assistant reconstructions. The file's directory is its session start date; the relevant messages were written July15.

| Original message | What it establishes |
| --- | --- |
| [July15 08:34:15Z, line556](/home/tom/notes/journal/2026/07/06/chats/claude/history.jsonl:556) | Externalizing the editor still made the original Claude window blank. |
| [09:28:41Z, line566](/home/tom/notes/journal/2026/07/06/chats/claude/history.jsonl:566) | The custom composer converted pasted-text/image placeholders into ordinary text and lost their contents. Native Ctrl+G preserved them. Tom proposed retaining native Ctrl+G and externalizing a read-only Ctrl+O-style conversation viewer instead. |
| [09:57:30Z, line571](/home/tom/notes/journal/2026/07/06/chats/claude/history.jsonl:571) | Tom selected the split/native-editor approach because it retained the full paste history and images. |
| [11:06:49Z, line598](/home/tom/notes/journal/2026/07/06/chats/claude/history.jsonl:598) | Retire the old Ctrl+Shift+G composer; native Ctrl+G plus companion viewer should do both. The same turn asks for the previous assistant response as comments at the top. |
| [11:28:01Z, line600](/home/tom/notes/journal/2026/07/06/chats/claude/history.jsonl:600) | Tom reports having live-tested the viewer, then requests final geometry and cleanup: real-file editor to the right, history viewer above the in-place prompt editor; close viewer when `:wq` loads the prompt. |

The corresponding [recovered G/O dossier](/home/tom/notes/journal/2026/11/26/herdr-core-ux/ctrl-g-o-lineage.md:1) cross-checks GitHub issue49/PR71, issues72/76/77, and the actual commits. [Issue49's recorded result](https://github.com/mecattaf/dotfiles/issues/49#issuecomment-4977593494) says Claude still blanked during its editor wait while pi did not. The final July15 geometry change [ee3f6b56](https://github.com/mecattaf/dotfiles/commit/ee3f6b561a9420c1f255f4c1f8e8c2effb88d5e7) removed the redundant separate composer and exit-code/mtime workaround. The final post-change Ctrl+G and leak tests were not run, even though an earlier viewer iteration was user-tested. These are compatible facts; “landed” is not a complete qualification receipt.

That old viewer was more elaborate than a pager: it resolved the live process/session, copied the transcript, started a second Claude against the copy, and used version-specific resume/transcript behavior. It must not be revived against the live hard-linked journal file. The readonly history source was distinct from terminal scrollback.

On [September1, line142](/home/tom/notes/journal/2026/09/01/chats/claude/09800513-f8a1-4755-8a57-14c8d85259f8.jsonl:142), Tom intentionally selected a different **blank compose-and-deliver** action and retired the old Kitty/zmx scaffolding. September commits removed annex, briefly mapped Herdr fork/scrollback to old chords, then removed herdr-kitten. That was a deliberate product evolution, not a feature accidentally lost during the December Domicile upgrade.

For native app switching, the [October14 original user turn](/home/tom/notes/journal/2026/10/14/chats/codex/rollout-2026-10-14T04-35-37-01a13843-e8ef-7b60-b14a-d38c1717c976.jsonl:96) asks to alternate a Kitty Herdr session and web chat without a browser terminal. [Line133](/home/tom/notes/journal/2026/10/14/chats/codex/rollout-2026-10-14T04-35-37-01a13843-e8ef-7b60-b14a-d38c1717c976.jsonl:133) asks for contextual interleaving without visible tabs; [line161](/home/tom/notes/journal/2026/10/14/chats/codex/rollout-2026-10-14T04-35-37-01a13843-e8ef-7b60-b14a-d38c1717c976.jsonl:161) says the aim is reduced cognitive load. The latest request chooses Domicile-side switching and governs today's placement.

The existing [native Nvim lineage audit](/tmp/dotfiles-efficiency-audit-20261203/nvim-lineage.md:1) captures November's exact user choices and [PR818](https://github.com/mecattaf/dotfiles/pull/818). Its native Nvim transport/session work remains useful; its overlay presentation should not be treated as today's final UX.

## Current supported contracts

### Codex 0.169.0

The installed version was resolved read-only from its Nix store path. The exact upstream tag `rust-v0.169.0`, rather than merely latest main, establishes:

- [external_editor.rs](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/tui/src/external_editor.rs): resolve VISUAL before EDITOR; create/write a protected `.md` temporary file; spawn the command with the path as its final argument; await exit; return an error on nonzero status; read edited text on success. Its TempPath lifecycle then removes the file.
- [app/input.rs:332](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/tui/src/app/input.rs#L332): seed from the pending composer, hand over the terminal, await the editor, restore TUI state, then apply successful returned text. Failure displays an error instead of applying an edit.
- [chat_composer.rs:1315](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/tui/src/bottom_pane/chat_composer.rs#L1315): native import keeps image attachments whose placeholder labels remain in the returned text and rebuilds atomic image elements. A label copied to another unrelated composer is not an attachment transfer protocol.

Official [Prompt editor documentation](https://learn.chatgpt.com/docs/cli-customization#prompt-editor) describes the user-facing completion step: save and close the editor, then review/send the returned composer text. Saving is not sending.

Codex uses an asynchronous process wait. That does not make the same TUI independently interactive during terminal handoff; avoid claiming all backend work stops, since app-server work has separate ownership. This differs from Claude's synchronous JS process wait below.

### Claude Code 2.1.331

Current installed bundle, read without launching a session:

`/nix/store/iqihkd5mpqkspx2wimb1m6syq915r6nf-claude-code-2.1.331/bin/.claude-wrapped`

The external-editor module was extracted as inert text only into [claude-external-editor-2.1.331.js](/tmp/dotfiles-followup-20261203/claude-external-editor-2.1.331.js:1). It was not sourced or executed. Relevant observations:

- The resolver uses configured host editor when present, otherwise VISUAL/EDITOR and fallback detection.
- The prompt path imports `spawnSync`; it pauses terminal rendering, invokes the editor, reads the file only after success, and cleans it up in `finally`.
- An unknown/terminal editor command enters the alternate screen. A small name-based GUI-editor list uses a non-clearing handoff, but still invokes the synchronous command. Renaming a wrapper to impersonate `code` would merely exploit that classifier; it would not restore live Claude processing.
- Nonzero status/signal/spawn failure returns no edit and a warning; the caller retains the original composer. A wrapper must not return success merely because it launched a local UI.
- Native draft export/import receives the existing pasted-content map. That is the contract the July screen scraper lost.
- The previous-response context option exists in this installed bundle, is limited to the last50 lines of cleaned context, and strips its marked block on return. It is not a full conversation viewer.

The official [Interactive mode reference](https://code.claude.com/docs/en/interactive-mode) documents native Ctrl+G/Ctrl+X Ctrl+E, the previous-response context option, prompt stash/restore including pasted content, and fullscreen transcript export to editor (`Ctrl+O`, then `v`) or terminal scrollback (`[`). These are useful native pieces; they do not promise a concurrently interactive second TUI view.

A read of only the named keys found no explicit `externalEditorContext` value in the NAS `~/.claude.json` or `~/.claude/settings.json`. The bundled default is false; a particular running session can still have other overrides, so its live setting was not asserted or changed. The official [setting reference](https://code.claude.com/docs/en/settings-reference#externaleditorcontext) places this preference in `~/.claude.json` and explicitly says it is ignored in `settings.json`. A fleet change must therefore use its proper preference mechanism, rather than adding an inert field to the existing settings file. The previous-response option has a native50-line limit; the current [upstream request107673](https://github.com/anthropics/claude-code/issues/107673) asks to make that configurable. It should not be sold as a replacement for reading an arbitrarily long conversation.

Two current upstream reports closely match this history. [Claude issue20045](https://github.com/anthropics/claude-code/issues/20045) requests retaining visible chat with unrecognized GUI editors; its comments distinguish a non-clearing handoff from live scrolling. [Issue103590](https://github.com/anthropics/claude-code/issues/103590), open when checked, reports the synchronous editor wait blocking streamed response handling and peer messages in2.1.304. The same spawnSync mechanism remains in the installed2.1.331 source. This source match does not prove a specific watchdog failure on Tom's Linux host, so no such runtime failure is claimed.

Practical consequence: **native Ctrl+G at an idle prompt is the simple faithful path. A long-lived prompt editor while Claude is actively responding cannot be advertised as harmless concurrent composition on this version.** Writing a separate ordinary draft while the harness runs is possible, but delivering it later is a distinct operation with its own acceptance rules.

### Native Nvim remote is not an editor-completion API

The Neovim lane checked the exact0.13 pin's `runtime/doc/remote.txt`: `--remote-wait`, `--remote-wait-silent`, `--remote-tab-wait` and `--remote-tab-wait-silent` are explicitly unsupported. There is no ready-made Nvim wait switch to add to PR818 and call this solved.

Three events have different meanings:

| Event | Meaning |
| --- | --- |
| Local Kitty/Nvim UI launch acknowledged | The view opened. No guarantee the prompt file changed. |
| Nvim UI detached or network disconnected | NAS editor may retain dirty buffers. No guarantee of save or edit completion. |
| User explicitly saves and finishes the prompt transaction | Only this may allow a waiting native editor command to return success and the harness to import the file. |

Do not use file mtime, window close, socket loss or `:detach` as a silent substitute for the third event. Native temporary-file cleanup also means reconnecting to an editor after the harness already read/deleted its file is not a valid recovery design.

## Proposed division of responsibilities

| Operation | Native owner | Suggested behavior |
| --- | --- | --- |
| Ordinary project/text editing | NAS Nvim server + direct local Nvim UI in Kitty | Independent OS window; survives view hide and client detach; Domicile associates it with the relevant shell context. |
| Edit the current harness prompt | Claude/Codex native Ctrl+G | Keep simple Nvim-in-hc as a scoped exception for now; preserve the harness's attachment transaction; finish with write/quit, cancel with nonzero exit. |
| Compose a new independent draft while a harness works | Ordinary direct remote Nvim | Keep a durable ordinary draft file/buffer; later explicit delivery to the intended composer, once the owning harness supports a reliable import. Do not scrape existing prompt placeholders or auto-send Enter. |
| Read the recorded conversation | Harness native transcript/export or a read-only semantic chat view | Separate from terminal history and from prompt files. Prefer current native export over restoring the old second-Claude snapshot contraption. |
| Inspect local terminal scrollback | Kitty + local Nvim | Retain existing local behavior. It has no need to enter hc or use native remote transport. |

A future direct remote editor for Ctrl+G is possible only with a **separate blocking transaction adapter**, not by repurposing asynchronous `vi`. That adapter must keep a NAS waiter alive until explicit completion, preserve recovery data on failure, return nonzero on cancel/transport failure, and never turn a disconnect into success. This adds lifecycle complexity and still does not cure Claude's synchronous wait. It should remain a deliberate follow-up, not part of today's configuration simplification.

With the simple in-hc exception, the native prompt editor temporarily occupies the harness terminal itself. A Domicile toggle can show the associated semantic history/chat view while that terminal holds Nvim, but it must not pretend the blocked CLI composer can accept another edit or message transaction. For genuinely independent composition while Claude works, use an ordinary durable draft and a later deliberate delivery. That preserves the distinction between changing views and completing a native prompt-edit transaction.

## Domicile warm switching: feasible scope and limits

The current native SDK already offers [Windows.list/focus/on/setBounds](/tmp/domicile-candidate-20261202/platform/sdk/core/src/desktop/windows.ts:27), and dotfiles already map native `group()` plus `layout("tabbed")`. No Kitty tabs or browser terminal are required for two distinct Kitty OS windows. The shell can retain a pair/group and choose which occurrence is visible and focused.

Native [embedding documentation](/tmp/domicile-candidate-20261202/platform/sdk/core/docs/ELEMENTS.md:41) says a hidden `<app>` reports an empty bounds box. The [compositor implementation](/tmp/domicile-candidate-20261202/platform/core/compositor/src/client_requests.rs:764) hides it without replacing the last real box, retaining monitor/scale. The existing [hidden-window source test](/tmp/domicile-candidate-20261202/platform/core/compositor/tests/hidden_windows.rs:1) covers suspended state, roughly1Hz callbacks and resuming full drawing. These are inspected upstream tests, not rerun qualification of the user's desktop. Hidden need not mean zero-sized Kitty PTY, server restart or lost buffer.

The Ovis [donor study](/home/tom/notes/journal/2026/11/21/design-corpus/sources/61-ovis-inbox-resource-compositions.md:10) supplies a useful presentation principle: keep warm slots mounted and inert, retain their geometry, and separate hide, close and release. It is behavioral inspiration, not a reason to adopt Ovis runtime or inspect the current agency implementation.

Future integration should preserve:

- **Context identity:** associate the intended hc station and NAS editor session, not whichever Kitty currently has focus when a delayed launch completes.
- **View identity:** a native window occurrence is not the NAS process. Remove a stale view association on actual close; a network failure is not proof the NAS editor ended.
- **Focus:** release keys to the newly shown native window, keep hidden views inert, and restore the originating shell/chat when the editor closes. Switching must not replay input or create a station just to find it.
- **Geometry:** the paired views occupy the same chosen desktop slot, preserving each one's useful dimensions while hidden. Avoid unmounting a terminal just to hide it.
- **Lifetime:** explicit close may end a view; it must not silently issue `qall!`, kill a NAS editor, end a harness, or discard a dirty draft. Desktop restart/layout restoration is separate from NAS editor recovery.

Web companions have an extra boundary: [Browser.discard](/tmp/domicile-candidate-20261202/platform/sdk/core/src/desktop/browser.ts:209) retains history/scroll but explicitly loses typed text. A `display:none` `<webview>` does not count as a shown page. Therefore a warm semantic chat view needs deliberate retained-view and draft ownership, especially during memory pressure. “Mounted” alone is not a persistent draft guarantee. This pass did not inspect agency implementation or claim that policy already exists.

## Focused acceptance checks for the later implementation

These are useful regression checks when implementing the selected UX, not a request to perturb today's live client:

1. Start ordinary direct remote Nvim in a new Kitty OS window; pair with the originating shell; repeatedly switch via Domicile. Both native processes/PTY sizes stay stable; no duplicate editor or hc station appears.
2. For native Ctrl+G, test existing multiline paste plus image attachment, modify surrounding text, save/quit, and verify attachments remain real attachments in the unsent composer. Test `:cq`/editor failure preserves original prompt.
3. Break network and kill only the local UI during a dirty remote edit. Reconnect recovers NAS dirty named and unnamed buffers; do not claim keys never acknowledged by the server are durable.
4. Explicitly distinguish prompt-save completion from detach. A disconnected/closed direct prompt UI must leave recoverable data and cannot acknowledge success before file writeback.
5. Hide/unhide the web companion with a dirty draft and reader position, then exercise memory-pressure/discard policy in isolation. No view transition should discard its draft or pretend a save completed.

No binding or integration code was changed in this research lane. The immediate recommendation is scoped native prompt editing plus independent direct remote file editing, with Domicile-side pairing as the separately specified presentation work.
