{
  config,
  inputs,
  lib,
  osConfig,
  pkgs,
  ...
}:
# Only the core and its supervisor belong here. The running profile owns plugin bundles.
let
  agency = inputs.agency.packages.${pkgs.stdenv.hostPlatform.system}.agency;
in
lib.mkIf (osConfig.myFleet.has "brain") {
  home.packages = [ agency ];

  systemd.user.services.agency-core = {
    Unit = {
      Description = "agency core (profile default, home ~/.agency/core)";
      Documentation = [ "https://github.com/agency-agency/agency#run" ];
      # A running plugin can hold active tickets. Adopt core upgrades when idle.
      X-SwitchMethod = "keep-old";
      StartLimitIntervalSec = 60;
      StartLimitBurst = 3;
    };
    Service = {
      Type = "exec";
      WorkingDirectory = "%h";
      UnsetEnvironment = config.systemd.user.services.hc-core.Service.UnsetEnvironment;
      ExecStart = "${agency}/bin/agency";
      Restart = "on-failure";
      RestartSec = 5;
    };
    Install.WantedBy = [ "default.target" ];
  };
}
