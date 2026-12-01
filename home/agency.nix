{
  inputs,
  lib,
  osConfig,
  pkgs,
  ...
}:
# agency: a core that runs plugins, driven by the `agency` command, whose
# plugins are installed, changed and reloaded while it runs, outside the Nix
# store. It owns only ~/.agency/core; this file puts the command on PATH and
# adds nothing else (no unit, no file, no variable).
lib.mkIf (osConfig.myFleet.has "brain") {
  home.packages = [ inputs.agency.packages.${pkgs.stdenv.hostPlatform.system}.agency ];
}
