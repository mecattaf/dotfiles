# A desk notification when work on the Agency floor starts waiting on a person.
# Off by default. The script is home/dot_local/bin/floor-tell; docs/floor-tell.md.
{
  config,
  lib,
  osConfig,
  pkgs,
  ...
}:
let
  cfg = config.services.floorTell;
  isSeat = osConfig.myFleet.has "seat";
in
{
  options.services.floorTell = {
    enable = lib.mkEnableOption "desk notifications, on a seat host, for floor work that waits on a person";
    machine = lib.mkOption {
      type = lib.types.str;
      default = "nas";
      description = ''
        The name this host's hc core gives the brain host (`hc machine ls`).
        domicile-terminal registers it as `nas`.
      '';
    };
  };

  config = lib.mkIf (cfg.enable && isSeat) {
    systemd.user.services.floor-tell = {
      Unit = {
        Description = "Desk notification when floor work waits on a person";
        After = [
          "graphical-session.target"
          "hc-core.service"
        ];
        PartOf = [ "graphical-session.target" ];
      };
      Service = {
        Environment = [
          "FLOOR_TELL_MACHINE=${cfg.machine}"
          "PATH=${
            lib.makeBinPath [
              pkgs.coreutils
              pkgs.jq
              pkgs.libnotify
              pkgs.llm-agents.herdr-core
            ]
          }"
        ];
        # Always the default session on its default socket.
        UnsetEnvironment = config.systemd.user.services.hc-core.Service.UnsetEnvironment;
        # Any hc client call starts a missing core. Only hc-core.service may do
        # that, so fail here instead and look again after RestartSec.
        ExecStartPre = "${pkgs.coreutils}/bin/test -S %t/herdr-core/default.sock";
        ExecStart = "%h/.local/bin/floor-tell";
        Restart = "on-failure";
        RestartSec = 30;
      };
      Install.WantedBy = [ "graphical-session.target" ];
    };
  };
}
