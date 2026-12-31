{ pkgs, configurations }:
# The script against stub hc and notify-send, and the unit home/floor-tell.nix
# makes: none on any host as shipped, one on the seat when switched on.
let
  inherit (pkgs) lib;
  homeOf = host: host.config.home-manager.users.tom;
  enabled =
    host:
    homeOf (
      host.extendModules {
        modules = [ { home-manager.users.tom.services.floorTell.enable = true; } ];
      }
    );
  seat = enabled configurations.client;
  unit = seat.systemd.user.services.floor-tell;
in
assert lib.all (host: !((homeOf host).systemd.user.services ? floor-tell)) (
  lib.attrValues configurations
);
assert !((enabled configurations.nas).systemd.user.services ? floor-tell);
assert unit.Service.Restart == "on-failure" && unit.Service.RestartSec == 30;
assert builtins.elem "hc-core.service" unit.Unit.After;
assert builtins.elem "FLOOR_TELL_MACHINE=nas" unit.Service.Environment;
assert builtins.elem "HC_SOCKET" unit.Service.UnsetEnvironment;
assert builtins.elem "floor-tell" seat.rawDotfiles.programs;
pkgs.runCommand "floor-tell"
  {
    nativeBuildInputs = [
      pkgs.jq
      pkgs.python3
    ];
  }
  ''
    export PYTHONDONTWRITEBYTECODE=1
    export FLOOR_TELL_SCRIPT=${../../home/dot_local/bin/floor-tell}
    python3 -m unittest discover -s ${./.} -p 'test_*.py' -v
    touch "$out"
  ''
