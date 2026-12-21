# Dotfiles

Read [runtime rules](home/agent-runtime-rules.md) first. Use `gh` as `mecattaf` for every GitHub write. Keep imported release text in collision-safe literal fences.

## Work safely

- Keep credentials, harnesses and sessions on NAS. Build only on `strix-coordinator`. Check `df -h /nix` there before each build and stop below 25 GB free. Leave `strix-worker` dormant.
- Isolate runtime tests on the target with `~/.local/bin/runtime-test -- …`. Preserve live PTYs and `hc-core`’s `keep-old`. Only a person outside hc runs `hc-restart-clean`.
- Check the flake, build affected systems and inspect dry activation. Fast-forward `~/mecattaf/dotfiles` before NAS activation. Other hosts use in-store files.
- Follow `~/.agency/protocols/fleet-update`. Activate only idle, inspected hosts. Get Tom’s go for each one-shot boot with the previous generation as fallback. Verify Strix, then client, then NAS.

## Keep these boundaries

- Preserve state versions. Hold one released PC kernel outside rolling updates. Change the pin, lock and assertions together. PS4 boots externally. Only Strix coordinator uses in-tree XDNA with `iommu=pt`.
- [Domicile](docs/client-domicile.md) owns the Zenbook session. Imagine ships independently. Keep speech input off.
- Use the latest stable [Gufo](docs/gufo-demand.md) on one Strix through llama-swap. Keep sensitive work local. Model acquisition, loans and deletion need separate instructions. Preserve original call evidence, [handwriting records](docs/handwriting-intake.md) and [speech receipts](docs/speech-operations.md).
- Keep logins isolated and preferences writable. Rony’s temporary seat stays separate. Use explicit dsh profiles for plugins. [Metered credentials](docs/free-lanes.md) require Tom’s consent.
- Skills live outside dotfiles. Put agent jobs in `.agency/scheduled/` and use the existing [heartbeat](docs/scheduled.md). Keep the floor clock-free.

Put rationale and measurements in commits and PRs. Keep inline comments for constraints the code cannot express.
