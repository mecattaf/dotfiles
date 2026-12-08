# Native-tool audit evidence — 3 December 2026

> The generated evidence (`receipts/`, `probes/`, `fixture-inputs/`, `SHA256SUMS.json`, `inventory.json`) is no longer in
> the tree. It stays in Git history at commit
> [3b6ff0a1](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03), and
> the links below point there.

Start with the [consolidated review](../native-tools-review-2026-12-03.md).
This directory preserves source reviews and selected synthetic receipts from
this research pass. It contains no production clipboard database, recording,
credential, private SSH key, live chat transcript or source-checkout tarball.
It is evidence, not an installed clipboard service or an unattended test suite.

| Report | Scope |
| --- | --- |
| [Clipboard selection and lineage](clipboard-selection.md) | Actual older backends; Clipvault source build, limits, retention, storage and resources |
| [Sync contract review](sync-contract-review.md) | One-origin SQLite replication; pending/claim races and native supervision |
| [Domicile coexistence](domicile-clipboard-coexistence.md) | Private inner-Wayland text/image copy, restore and capture sidecar |
| [Recovery and held Nvim window](same-window-recovery.md) | Native hc reconnect, native Nvim retained sessions and manual same-window recovery |
| [Native hc capabilities](hc-native-usage.md) | Existing APIs, concrete integration candidates and guard boundaries |
| [Independent native upload](independent-native-put.md) | One extra SSH channel into the same core; bulk/typing queue isolation |
| [CLI coverage](remaining-cli-audit.md) | Reviewed helpers, reproduced error contracts and deliberate exceptions |
| [Nix/service coverage](remaining-nix-services-audit.md) | Exact pinned native behavior, role gates, offline prefs and rollback boundaries |
| [Remaining data-tool coverage](remaining-data-tools-audit.md) | Home Manager ordering, artifact URIs, fonts and manual printing |
| [Independent update readiness](update-readiness-review.md) | Snapshot review separating source readiness from deployment acceptance |
| [Final source review](final-native-candidate-review.md) | Independent review that caught and confirmed the Nvim lock graph correction |
| [Links/recording open seams](links-recording-open-seams.md) | Native preview routing, local scrollback and offline transfer delivery boundaries |
| [Clipboard source/test receipt](clipboard-history-source-receipt.md) | Released package, minimal native services and 11 passing VM scenarios |
| [Independent clipboard source review](clipboard-source-independent-review.md) | Frozen source hashes, interrupted-store defect correction and remaining UX/field seams |
| [Storage/artifact source fix](native-storage-artifact-fixes-receipt.md) | Corrected DAG ordering and actual built-wrapper URI tests |
| [Navidrome source fix](navidrome-scan-fix-receipt.md) | HTTP/API/status handling with both selected Fish versions |
| [Tailscale source fix](tailscale-native-set-fix.md) | Remove obsolete pre-wait while preserving preferences and security |

`receipts/` contains observed JSON, selected diagnostic logs and build/evaluation
results. Empty logs are retained where stdout went into a separate JSON receipt.
Initial failures and superseded controls remain identified by their names and
reports; they are not counted as successful final qualification. In particular,
`native-put-initial-results.json` has an earlier mixed phase cohort. Use
`native-put-results.json` for the corrected upload-active sample cohort, and
`independent-native-put-results.json` for the direct SSH isolation experiment.

`probes/` contains byte-identical copies of the experimental scripts and Nix
recipes. Run runtime-sensitive probes only on Strix through target-side
`runtime-test`; do not source their fragments or execute them against NAS's live
runtime. GUI probes also require the permitted render node. Reproduction must
check the exact selected source/pins and inspect the complete intended input.
No test here warrants restarting a live core, compositor or user manager.

The probes retain their actual machine-specific store and staging paths:

- Native Nvim lifecycle/hold probes use the exact Nvim `8cf5599` and Kitty 0.50
  closures and staged adapter/options files from PR818's earlier `8540e24c`
  snapshot. Those source inputs are already preserved under the preceding
  [follow-up fixture inputs](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/terminal-editor-followup-2026-12-03/fixture-inputs).
  The newer in-hc clipboard-guard probe instead needs `options.lua` from
  [PR818 commit 6412ca34](https://github.com/mecattaf/dotfiles/commit/6412ca3466d4f484443ebb516125cd9e1ca3fe79)
  at `/tmp/native-nvim-hc-clipboard-20261203`. Its JSON records that exact delta.
- Clipvault's proof recipe refers to a staged fleet flake and to upstream
  released `v1.3.0` source/Cargo.lock under `/tmp/clipboard-selection-20261203/src`.
  Stage those exact inputs on compute or deliberately update scratch paths and
  record that adaptation. The recipe is not a portable declared fleet package.
  It links current Nix SQLite through pkg-config; the original resource probe
  starts with the upstream binary, while linked-build receipts use the source
  build as explained in the report. The later linked measurements supersede
  older binary numbers where they differ.
- The private Domicile probe also requires the original desktop package/fonts,
  a synthetic wallpaper and an empty config directory under its recorded
  `/tmp/domicile-typing-20261203/assets` tree. Its small CDP helper and exact
  private D-Bus/font configuration files are preserved under
  `fixture-inputs/coexistence/`; place `cdp_rpc.py` beside the staged probe and
  the two configuration files in the expected assets tree. The wallpaper can
  be a deliberately regenerated synthetic image; record that input change.
  No desktop/browser bundle or generated private profile is archived here.
- The original Navidrome contract probe expects the standalone maintained Fish
  function at `/tmp/navidrome-scan-original.fish`, from canonical `cdf6dcc8`.
  The music routing probe expects the corresponding `pkgs/music-acquire`
  package staged at `/tmp/music-acquire-cli-audit-20261203`. They use fake
  subprocess/network boundaries and dummy credentials, not a live service.
  Fixed Navidrome behavior is covered by the source branch's repository tests
  and the two archived successful Fish logs.
- Storage DAG and artifact-wrapper probes use the source-fix checkout and
  actual built wrapper identified in their receipts. Rebuild a fresh selected
  target on Strix after checking `/nix` free space; do not infer a future
  merged generation from the output path of an older snapshot.

Reports are time-stamped snapshots. Later source fixes do not rewrite the
original observations. The independent update-readiness review predates some
follow-up commits; the consolidated review records the final disposition.
The archived full-client build/evaluation at `4f879445` covers that exact
combined source, not subsequent cherry-picks, current main or a NAS generation.
The [complete candidate receipt](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/complete-native-candidate-qualification.json)
identifies652ffaf9 and passing full client/NAS builds plus seven relevant checks,
including the new clipboard source and strict lock-file guard. The earlier
8604b5c5 receipt remains as an exact intermediate snapshot.
The strict corrected lock graph and actual native Nvim reruns have separate
receipts. Earlier fixture failures remain preserved with their causes.
The unrelated pending llm-agents input bump in PR825 was not included.
The later clipboard VM logs preserve failed fixtures and the passing run;
keys were generated only inside the disposable VM and are not archived.
The watcher-lifetime fixture uses an environment recorder, while real
wl-paste/Clipvault/Domicile coexistence is a separate private desktop proof.

Markdown links to archived evidence were made relative; source-file citations
into canonical dotfiles and the native-hc branch were changed to immutable
GitHub commit URLs. Original local journal citations remain read-only citations,
and local Nix-store/staging references remain provenance. The two older
`/tmp/dotfiles-efficiency-audit-20261203/{AUDIT.md,fleet-first-pass.md}` links in
the CLI appendix and exact Kitty store-file links in the recovery appendix are
not packaged here. The preceding consolidated report preserves the wider
context; these temporary external paths are not portable download links.

The archive's `inventory.json` and `SHA256SUMS.json` (hashes of every archived
file) are in that commit. The older `receipts/clipboard-proof-sha256.json` is the
original producer manifest: its report hash predates the archive's link
rewriting, and its basenames map to that commit's probes and receipts.
