# Model storage transactions

[The catalogue](../../lib/local-models.nix), [file layout](../../lib/model-store.nix), [NAS fetch](../../hosts/nas/models.nix) and [device loans](../../modules/local-models.nix) have distinct jobs. Keep the NAS library at `/mnt/nas/models/weights` separate from device copies under `/var/lib/local-models`.

- **Inspect.** Use the [gallery](../gufo-demand.md) and compare the target's `/etc/local-models/wanted.json` with mounted storage. Check expected paths, sizes and hashes as needed. A directory outside the catalogue may be intentional. Never infer permission to prune it.
- **Acquire or restore only on instruction.** Verify revision, hashes, access, space and scope. NAS `library-fetch` can fetch the whole eligible collection. Verify the manifest before starting it. Restore imported artifacts from verified copies. On the coordinator review `sudo local-models-borrow --dry-run` and use `--yes` only for the approved loan.
- **Retire only on explicit instruction.** First secure an independent SHA-256-verified copy of irreplaceable material on separately protected storage. Verify actual backup coverage first. The NAS snapshot module is disabled. Mirroring propagates deletions. The voice reference copy is under `/mnt/nas/documents/voice-references/qwen-k2so-midway-b/`.
- Remove catalogue rows, consumers, selections and assertions together. Record the decision in Git. Merge, deploy and verify the installed wanted sets. Before any NAS deletion, append ID, bytes, date, reason and known source URL to `weights/RETIRED-<date>.tsv`. Re-list each explicitly named directory. Never use a glob or computed deletion target. On devices review `sudo local-models-prune --dry-run` and require a matching approved plan before `--yes`.

Check `local-model-transactions`. Preserve the [prune guards](../../pkgs/local-models-prune.nix).
