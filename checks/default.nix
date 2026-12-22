{
  pkgs,
  self,
  inputs,
  system,
}:
let
  common = {
    inherit pkgs self;
    inherit (inputs.nixpkgs) lib;
  };
in
import ./source.nix common
// import ./client.nix common
// import ./fleet.nix common
// import ./connectivity.nix (common // { inherit inputs system; })
// import ./nas.nix common
// import ./home.nix (common // { inherit inputs; })
// import ./agents.nix { inherit pkgs self inputs; }
// import ./dsh.nix { inherit pkgs self; }
// import ./models.nix (common // { inherit inputs; })
// import ./speech.nix { inherit pkgs self; }
// import ./printing.nix common
