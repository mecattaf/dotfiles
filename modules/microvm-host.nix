{ inputs, pkgs, ... }:
let
  guest = inputs.nixpkgs.lib.nixosSystem {
    specialArgs = { inherit inputs; };
    modules = [
      ../pkgs/vm/guest.nix
      { nixpkgs.pkgs = pkgs; }
    ];
  };
in
{
  imports = [ inputs.microvm.nixosModules.host ];
  microvm.host.enable = true;

  # `vm` on the NAS starts this runner; it needs no declared VM and no state.
  environment.etc."vm/guest".source = guest.config.microvm.declaredRunner;
}
