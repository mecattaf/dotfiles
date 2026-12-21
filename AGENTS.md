# Dotfiles

Read [runtime rules](home/agent-runtime-rules.md) first. Pick the matching [task guide](docs/README.md) before acting. Follow its source links for the current contract. Load historical evidence only to answer a specific question.

- Use `gh` as `mecattaf`. Check the login before each GitHub write and verify authorship afterwards. Fence imported release text with collision-safe delimiters.
- Keep credentials and sessions on NAS. Build on `strix-coordinator` only. Check `df -h /nix` there before each build and stop below 25 GB free. Leave `strix-worker` dormant.
- Isolate runtime tests on the target with `~/.local/bin/runtime-test -- …`. Preserve live terminals. Check the [rollout gates](docs/fleet.md) before any deployment or reboot.
- Keep sensitive work local. Get explicit permission for metered credentials and for acquiring, borrowing or deleting models. Preserve originals, corrections and receipts.
- Prefer native configuration. Record rationale in commits and measurements in PRs. Keep inline comments for constraints the code cannot express.
