{ inputs, pkgs, ... }:
# The held kernel input (flake.nix, nixpkgs-kernel), with the same expression as
# modules/strix.nix, so the fleet shares one kernel derivation.
{
  boot.kernelPackages =
    (import inputs.nixpkgs-kernel {
      inherit (pkgs.stdenv.hostPlatform) system;
      config.allowUnfree = true;
    }).linuxPackages_7_4;
}
