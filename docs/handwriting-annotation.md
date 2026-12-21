# Review and backup

Read [the service and backup units](../modules/handwriting-annotation.nix) before touching state.

- The private review site is `https://handwriting.internal`. Verify NAS DNS, Caddy trust, the loopback service and existing state. Do not bypass certificate checks. Missing `tasks.json` skips startup. Never seed or reset a queue as a repair.
- Preserve `/var/lib/handwriting-annotation` and `/var/lib/handwriting-intake` in full, including databases, WAL, locks and evidence. Append corrections with actor and source references. Keep literal readings, intended spelling and writer decisions distinct. Model review cannot override the writer. Visual examples require explicit writer approval of the crop and exact label. Exclude reopened or revoked examples from future packets while preserving history.
- Backup units `handwriting-annotation-backup` and `handwriting-intake-backup` run manually. Verify the documents mount first. Use application snapshots and check the timestamped outputs under `/mnt/nas/documents/`. Copying an open database alone can lose changes.

For deployment receipts see [the annotation record](https://github.com/mecattaf/dotfiles/blob/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs/handwriting-annotation.md).
