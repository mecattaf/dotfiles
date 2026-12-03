# Terminal and editor follow-up, 3 December 2026

Tom's current choices supersede the earlier audit's alternatives:

- Use Herdr Core's native machine route, with Kitty as the terminal. SSH
  carries the supported non-PTY connection; no new network bridge is selected.
- Ordinary fish supplies the prompt and command history. Keep the blue full
  path, leading blank line and orange arrow. Atuin and Starship are retired.
  The archived Atuin export and existing data are not deleted.
- Neovim runs on both NixOS ends. The ordinary editor is native remote Nvim
  in its own local Kitty view, with Kitten SSH as the preferred entrypoint.
  Local Nvim for Kitty scrollback remains. Broad plugin cleanup is deferred.
- Preserve unsaved NAS buffers over connection loss. Input that never reaches
  the server is a separate offline-editing question, not a persistence promise.
- Warm view switching belongs to Domicile, including the TUI/chat pairing.
  Hidden native Kitty tabs are not the chosen integration.
- Native Claude/Codex external editors have their own process-completion
  contract. The async ordinary `vi` launcher is not a suitable drop-in
  `VISUAL` until that contract is deliberately handled. An editor inside hc
  may be an explicit exception for this use.
- The new clipboard target is durable local capture on Zenbook plus eventual
  NAS history replication. It must keep working offline and preserve history
  across reboots, without a heavy polling client. This supersedes October's
  client-only/no-sharing proposal. Cliphist is being evaluated, not installed;
  syncing an open database file is not selected.
- HTML on NAS should open in the Domicile browser on Zenbook through an
  appropriate private URL. Hyperlinks, local scrollback and remote file
  identity require dedicated integration checks.

## This configuration change

Fish now provides the prompt without subprocess-backed SSH labels. Its native
status formatter shows failed commands/pipelines; editor diagnostics remain
separate. Existing shell aliases and terminal behavior are preserved.

Atuin's client, sync server, firewall rules and key delivery are removed.
The inactive ciphertext remains for recovery. The Strix home keep-list
deliberately retains old Atuin data so tool retirement cannot silently turn
into history deletion at the next boot. No new history service replaces it.

Huion's implementation and package source remain, gated by
`myHuion.enable`, which defaults false. The default profile installs no Huion
capture/upload services, udev trigger or Huion-specific BlueZ patch. Existing
spooled pages are not deleted. Re-enabling requires a later qualification.

No fleet activation is part of this source change. Source on NAS uses raw
links, so merging into its canonical checkout and adopting the declarations
must be coordinated with existing shell sessions. The current research
artifacts are under `/tmp/dotfiles-followup-20261203` on NAS.
