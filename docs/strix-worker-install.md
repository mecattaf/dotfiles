# Dormant worker

Leave this machine offline until Tom schedules its return. No builds, probes, enrollment or storage writes go there.

When the hardware arrives, compare [the host](../hosts/strix-worker/default.nix) and [disk layout](../hosts/strix-worker/disko.nix) with the actual board, drive IDs, boot mode and cabling. Confirm an independent backup and recovery path before any disk operation. Treat the [earlier installation plan](https://github.com/mecattaf/dotfiles/blob/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs/strix-worker-install.md) as historical evidence. Revalidate every device name and rollout assumption.

Keep credentials on NAS. Qualify connectivity, accelerators, RDMA and the shared control token separately before proposing a second builder or inference host.
