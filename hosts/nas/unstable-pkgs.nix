{
  inputs,
  pkgs,
  ...
}:
# The NAS base system rides nixpkgs-stable (#135), but a few packages are
# version-coupled to data or to a server this box already runs and must come
# from the main unstable input instead — currently the Immich module/package
# (hosts/nas/media.nix). attic-server was the other consumer until Attic was
# retired on 2026-11-25.
#
# Instantiating unstable is not free, so it happens exactly once here and is
# handed to the rest of the host as the `unstablePkgs` module argument. Doing
# it per-file would evaluate a second full nixpkgs for every consumer.
#
# kernelPkgs (freshPkgs from 2026-08-29 until 2026-12-08): same once-only rule
# for the held nixpkgs-kernel input. Its one consumer is ./kernel.nix: the NAS
# follows the same kernel as the client and strix-worker, independently of its
# stable userspace. Nothing but a kernel selection may take this argument. Leaves
# that should move with nixpkgs-fresh come through the flake's overlay list.
{
  _module.args.unstablePkgs = import inputs.nixpkgs {
    inherit (pkgs.stdenv.hostPlatform) system;
    config.allowUnfree = true;
  };
  _module.args.kernelPkgs = import inputs.nixpkgs-kernel {
    inherit (pkgs.stdenv.hostPlatform) system;
    config.allowUnfree = true;
  };
}
