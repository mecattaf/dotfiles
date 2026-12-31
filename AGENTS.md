# Dotfiles

Read [runtime rules](home/agent-runtime-rules.md) first. Pick the matching [task guide](docs/README.md) before acting. Follow its source links for the current contract. Load historical evidence only to answer a specific question.

- Use `gh` as `mecattaf`. Check the login before each GitHub write and verify authorship afterwards. Fence imported release text with collision-safe delimiters.
- Sessions, credentials and the one home stay on NAS. No browser runs on NAS, headless or not. Builds, tests and browser work run on `strix-coordinator`, as Nix builds or in ephemeral microVMs. The Strix keeps nothing but borrowed models: copy results back to NAS. Leave `strix-worker` dormant.
- Isolate runtime tests on the target with `~/.local/bin/runtime-test -- …`. Preserve live terminals. Check the [rollout gates](docs/fleet.md) before any deployment or reboot.
- Keep sensitive work local. Get explicit permission for metered credentials and for acquiring, borrowing or deleting models. Preserve originals, corrections and receipts.
- Prefer native configuration. Record rationale in commits and measurements in PRs. Keep inline comments for constraints the code cannot express.
