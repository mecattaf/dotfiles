# Native Tailscale preference unit

Branch: `fix/tailscale-native-set-20261203`

Commit: `d0f964c08fcf7ba5a340d28b6279593ea7a40498`

Base: `origin/main` at `c8cfe3a3753f4d40ea3c8c1a98accb29e9378d64`.

Pushed to `mecattaf/dotfiles`; GitHub confirms author and committer are both `mecattaf`. Identity was verified before pushing and authentication used `gh auth git-credential` scoped to that push. Root owns PR creation; no PR was created here.

The change removes the obsolete NAS-netmap polling wrapper and its 180-second unit timeout override. Native NixOS `tailscaled-set` ordering and `extraSetFlags` apply the existing preferences. Routes, MagicDNS, OpenSSH policy, host membership, interactive enrollment and credential boundaries are unchanged. Existing transport assertions now require native local-daemon ordering and no pre-start polling. Documentation explicitly limits the improvement to boot/switch latency, potentially avoiding a 120-second wait; this is not a steady-state terminal typing fix.

Validation on Strix passed:

- `fleet-agent-transport`, `closet-topology`, and `nas-topology` flake checks on the final formatted source, under `runtime-test`.
- Selected role/unit evaluation: three member oneshots, native daemon ordering, no ExecStartPre, unchanged flags and null auth key; dormant worker still has no unit.
- Pinned nixfmt 1.4.0 checks and `git diff --check`.
- Previous exact 1.98.8 private offline proof remains valid. NAS pin is 1.98.10, so that exact cached version was additionally tested in the same private offline fixture; all flag sets returned zero with NeedsLogin and no peers.
- `/nix` had 442 GB available before each build. Builds ran only on Strix.

No running daemon, actual connection, activation, Zenbook, enrollment, or route approval was touched. Journal, CA, battery and rollback findings remain deferred.

After push and author verification, the clean temporary NAS worktree and its Strix staging copy were removed. The branch and all review receipts remain available.

Receipts: [validation JSON](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/tailscale-native-set-validation.json), [NAS 1.98.10 offline proof](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/tailscale-static-prefs-nas-1.98.10-strix.json), [client/coordinator 1.98.8 offline proof](https://github.com/mecattaf/dotfiles/tree/3b6ff0a1/docs/native-tools-review-2026-12-03/receipts/tailscale-static-prefs-strix.json).
