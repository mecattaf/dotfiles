# Native storage / artifact fixes — ready for parent PR

- Branch: `fix/native-storage-artifact-contracts`
- Base: `origin/main` at `c8cfe3a3` when created.
- Commit: `a72a7a220396f4729fe9e42bd48bf4ce26e72b46`
- Pushed to `mecattaf/dotfiles`; GitHub REST confirms author **mecattaf** and committer **mecattaf**. `gh api user --jq .login` returned exactly `mecattaf` before commit and again immediately before push. Root owns PR creation; no PR was created here.
- Files changed: `home/utility-storage.nix`, `pkgs/artifact-view.nix` only (5 insertions, 2 deletions).

## Behavior

Home Manager's native `entryBetween` installs private intake path drop-ins after `writeBoundary` and before `reloadSystemd`. Artifact viewing converts the resolved path with Python `Path.as_uri()`, preserving selected Chrome app mode, explicit HTTP(S) targets, missing-index rejection and offline snapshot assets. No watcher/daemon, print behavior, receipt contract, storage path ownership or deployment was added.

## Validation

- `git diff --check`: passed.
- Exact locked Home Manager `079a3b5d1aa6a719920a51316253b7d6dd22738d` topoSort on Strix: previous graph places `reloadSystemd` before `utilityStorage`; fixed graph asserts `writeBoundary < utilityStorage < reloadSystemd`. See `qualify-storage-dag.nix` and `storage-dag-fixed-results.json`.
- On Strix, `/nix` had **442 GB available** immediately before the only build. `nix build --impure --no-link --print-out-paths --expr '(builtins.getFlake "path:/tmp/dotfiles-native-storage-artifact-20261203").nixosConfigurations.client.pkgs.artifact-view'` passed, including writeShellApplication's shell checks. Result: `/nix/store/kk07k2m4s56zrdcb4h7hjf774r9rc26w-artifact-view`.
- Built wrapper tested inside Strix `runtime-test` with private HOME/browser profiles. Chrome **157.0.8103.78** loaded the correct synthetic document for all six directory names: plain, space, `#`, `?`, `%`, Unicode. Explicit HTTP(S) URI stayed byte-for-byte unchanged; directory without index failed. See `qualify-artifact-view.py`, `artifact-view-fixed-results.json`.
- Chrome headless loading qualifies the actual wrapper-generated URI; graphical app window sizing and Domicile integration were not exercised. No live manager reload/restart was performed. The DAG test proves required ordering; live watcher reload/restart behavior remains a fleet-update validation concern.
- No Zenbook contact, printer requests, model calls, NAS builds or production edits. Manual raw printer IP and retired font-seeding README remain separate deferred leads in `remaining-data-tools-audit.md`.

The branch is pushed; the local temporary Git worktree can be removed without losing code. The staged Strix checkout and private synthetic browser logs remain under `/tmp` for parent inspection.
