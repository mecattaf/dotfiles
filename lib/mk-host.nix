{
  inputs,
  system,
  overlays,
}:
name:
{
  homeManager ? inputs.home-manager,
}:
inputs.nixpkgs.lib.nixosSystem {
  inherit system;
  specialArgs = {
    inherit inputs;
    lan = import ./lan.nix;
  };
  modules = [
    {
      nixpkgs.overlays = overlays;
      nixpkgs.config.allowUnfree = true;
    }
    ../modules/common.nix
    (../hosts + "/${name}")
    inputs.agenix.nixosModules.default
    inputs.disko.nixosModules.default
  ]
  ++ inputs.nixpkgs.lib.optionals (homeManager != null) [
    homeManager.nixosModules.home-manager
    {
      home-manager = {
        useGlobalPkgs = true;
        useUserPackages = true;
        extraSpecialArgs = { inherit inputs; };
        users.tom = import ../home/home.nix;
        backupFileExtension = "hm-bak";
      };
    }
  ];
}
