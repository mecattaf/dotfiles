> Later qualification: the lock graph and operator docs identified here were
> corrected in PR818; the combined source8604b5c5 built both full client and NAS
> generations and passed native Nvim reruns. See the
> [final qualification receipt](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/final-native-candidate-qualification.json).
> This report retains the original reviewed snapshot and findings.

# Final native candidate source review — 3 December 2026

Read-only review at approximately 14:50–14:55 UTC of the qualification worktree at
`4859e75fb93823e93d1358f77826c57a45dbcd3f`. No runtime test, build, client
connection, live clipboard/service operation, source edit or GitHub write was
performed by this lane. This report is the only file written.

**One blocking lockfile defect was found by the parent during the final
handoff and confirmed by this lane.** No additional blocking runtime source
bug was found in the implementation changes reviewed. This is an independent
source/receipt review, not a second run of their tests. The parent is correcting
the lockfile and preparing a merge with current main; that later source
requires its own recorded commit and qualification result.

## Correct the Nvim dependency graph before adoption

The reviewed lockfile contains two `nixpkgs_8` object keys. A strict duplicate
check must reject that, regardless of which entry a particular JSON parser
retains. The native Nvim leaf also points to `nixpkgs_7`, the existing unrelated
`4fe25e1` node, rather than its intended `619c39f` package set.

The exact upstream overlay `13cb005` source, available locally at
`/nix/store/xl34j1fwjn55i9z532x3qicfpk7yymrp-source/flake.lock`, establishes the
intended recipe dependencies: nixpkgs `619c39f6eac5d1ed6b8f073a9414baf7034b2356`
and flake-parts `ea2630b7470978622c7689a1ff75d2b389175399`. The explicit Nvim
source pin `8cf5599` remains the deliberate fleet override of that recipe.

The parent's minimum correction is sound: start with the current origin/main
graph, preserve all its non-Nvim nodes and references, then add unique
`neovim-nightly`, `neovim-src`, `nixpkgs-neovim` and `flake-parts-neovim` nodes.
Point only the new leaf at its own intended dependencies. This avoids another
numeric-node renaming merge. Earlier successful builds and behavioral tests
remain evidence for the implementation, but do not establish that the
corrected dependency graph was built. Build and run the relevant native Nvim
checks against the corrected binary before calling that source qualified.

## Included changes and preserved contracts

| Area | Source review result |
| --- | --- |
| Native hc | `domicile-terminal`, `domicile-hc-via`, client TOML and the native transport test tree match PR826's `b238b6a4`. The seat talks to a local relay and the NAS through guarded SSH `-T` and native hc connect. The Python helper replaces itself with SSH; it is not a terminal byte proxy. Plain SSH and local Fish remain explicit rescue choices. |
| Clean core ownership | Direct socket RPC, the declared clean systemd start, the default-session-only connect entry and protocol-only stdout remain. The NAS connect entry cannot fall back to a shell. The seat launcher rejects an existing conflicting machine association rather than silently replacing it. Terminal creation has no blind retry after an uncertain reply. |
| Native Nvim window | Ordinary seat and brain `vi` issue Kitty `launch --type=os-window --hold --self --source-window=state:self --cwd=~`. The internal `--ui` entry runs in place. The launcher waits for a bounded acknowledgement, not for editor exit, and does not retry an uncertain launch. Actual Kitty receipts show independent OS-window identity and no inherited `hc_addr` in the editor or held Fish. |
| Native Nvim recovery | Neovim owns SSH bootstrap, retained servers, tunnels and `:connect` recovery. The small Lua adapter preserves the concrete cwd/file request and same-directory selection contract. The exact internal `ssh_cmd` hook is guarded, and SSH failure is distinct from version mismatch. There is no exit-code restart loop; intentional quit and a broken UI can both exit zero. |
| Nvim clipboard and local exceptions | The latest `4859e75f` delta includes native `HC_TERMINAL_ID` alongside the existing native remote marker, so the permitted in-hc prompt editor uses the existing copy-only provider. `KITTY_SCROLLBACK_NVIM=true` is explicitly exempt. Ordinary `nvim`, blocking `EDITOR=nvim` and local scrollback remain separate from `vi`. Actual private hc/Nvim receipts establish exact OSC52 delete-copy bytes and cached paste, not physical clipboard acceptance. |
| Fish / Starship / Atuin | Native Fish prompt retains the full path, blank line, colored arrow and native failed-status display. Existing exact Fish 4.7.1/4.8.1 receipts cover failures, signals and pipeline outcomes. Starship initialization/package/config and active Atuin client/server/port/secret delivery declarations are removed; retained tool data is not deleted. |
| Huion | Default `myHuion.enable=false` gates its services, udev trigger and BlueZ patch together while retaining implementation. The temporary current-boot start prevention is separate from declarative adoption. No live Bluetooth restart is required by this review. |
| Navidrome | Curl uses native HTTP failure handling and parameter encoding. Start/API errors, unavailable status, malformed fields and failed completion do not become success. Existing two-version fixtures cover pretty JSON and URL-significant credentials. The selected change preserves the current server-mediated cold-start/config behavior rather than substituting an unqualified direct database scanner. |
| Utility storage / artifacts | `entryBetween ["reloadSystemd"] ["writeBoundary"]` puts private path overrides before HM's native reload; the exact locked DAG receipt establishes this ordering. `Path.resolve().as_uri()` correctly encodes special file names while preserving explicit HTTP(S), missing-index refusal and existing Chrome mode. It adds no watcher. |
| Tailscale | Only the obsolete NAS-netmap pre-wait and its timeout are removed. Existing preferences, SSH policy and role boundaries are unchanged. No current flag selects a peer exit node; both exact pinned versions accepted the static sets with zero peers in the private offline controls. This affects boot/switch waiting, not per-key latency. |

The reviewed tree includes the implementation deltas added since the older
`429af797` snapshot: verified GitHub identity rules, separate held Nvim OS
windows, native-feature preference, the three small helper/service fixes, and
the native hc clipboard marker. The parent owns the exact final commit ledger.

## Correct before handing over operator instructions

`docs/client-domicile.md:34–50` still described the retired outer Kitten SSH
carrier, its custom SSH-255 retry and the Nvim overlay. That is inconsistent
with the current executable source and could send the user down the wrong
recovery path. `home/nvim.nix:211` also called the new window an overlay.
The parent has accepted this documentation correction for PR818. The current
section of `docs/kitty-native-editors.md` already documents the selected
separate window and native recovery correctly; explicitly historical sections
need not be rewritten into current instructions.

## Remaining adoption and acceptance boundaries

1. **Qualify the actual current merged source.** The reviewed branch predates
   parallel main changes; do not activate it over newer agency work. Current
   origin/main already selects Domicile/Imagine `a7bd6e7` / `3d12567`.
   Canonical physical checkout `cdf6dcc8` is an ancestor with older pins;
   preserving those stale checkout pins is not the intended merge target.
   Preserve current origin/main's intentional inputs while adding the corrected
   Nvim leaf. The parent is doing this reconciliation in an isolated worktree.
2. **PR825 is not covered.** This candidate still has llm-agents `d70dfebd`
   and hc 0.1.22. The pending hc 0.1.23 input bump changes additional catalog
   dependencies and needs its own qualification if included. The exact-string
   native connection guard must also be rechecked against a changed hc pin.
3. **NAS before client.** Install compatible `hc-station connect` and the
   qualified native Nvim on NAS before a seat launcher depends on them. A raw
   file update does not upgrade the live hc core or transform an existing
   outer-SSH window. Preserve existing stations and harnesses; no blanket hc or
   user-manager restart follows from these changes.
4. **Physical seat acceptance remains.** Actual Zenbook Wi-Fi/Intel rendering,
   native hc same-station recovery, dirty Nvim recovery, yank/delete into
   Domicile history, ordinary local scrollback and intentional quit/window
   behavior need the eventual attended check. Private component receipts are
   useful but do not claim this final desktop path passed.
5. **Clipboard fleet integration is a separate deliverable.** Linked Clipvault
   storage/replication and private Domicile coexistence are established. The
   current reviewed candidate does not include production capture/sync units,
   their lossless offline catch-up lifecycle or durable picker integration.
   A new source integration lane is working independently; do not advertise
   that service as installed merely because the package proof passed.
6. **Keep the image replacement separate.** Independent native upload proves
   queue isolation, but the current 8 MiB/lifetime/mode contract and real
   harness import differ from the existing 32 MiB retained staging helper.
   The helper is deliberately not replaced in this candidate.

The native rollback helper, paper/recording failure retention, receipt checks,
NAS path ownership and clean-core safeguards remain justified. Deferred NAS,
CA, battery-hardware, BlueZ snapshot and media-preflight findings are not
blockers for these unrelated small fixes. Domicile switching remains the
user's separate pass. No finding here establishes the original typing
regression's trigger; the wireless path and post-adoption measurement remain
relevant.

## Reviewed evidence

- `update-readiness-review.md` (older snapshot, superseded where source advanced)
- `native-nvim-hc-clipboard-validation.json`
- `nvim-source-followup-kitty-window-results.json`
- `combined-held-window-build-results.json` (older `4f879445` build)
- `native-storage-artifact-fixes-receipt.md`
- `tailscale-native-set-validation.json`
- Native prompt receipts committed under the earlier report's evidence tree
- Current production entrypoints, relevant declarations and focused tests

Evidence files above live under `/tmp/dotfiles-next-pass-20261203` unless
otherwise stated. No GitHub identity write verification was needed in this
read-only lane. Every future write remains subject to the `mecattaf` rule.
