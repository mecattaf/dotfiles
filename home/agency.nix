{
  config,
  inputs,
  lib,
  osConfig,
  pkgs,
  ...
}:
# agency: a core that runs plugins, driven by the `agency` command, whose
# plugins are installed, changed and reloaded while it runs, outside the Nix
# store. The core owns ~/.agency/core (its home; AGENCY_HOME unset) and its
# socket $XDG_RUNTIME_DIR/agency-core/default.sock; pnpm keeps its own store.
#
# HOST ROLE. The brain runs the one core and carries the command. Compute and
# seat hosts carry neither: the command reaches only a core on its own
# machine (a Unix socket), and no always-running core is put on compute.
#
# STARTUP. Upstream's supported start is `agency` with no arguments: a
# foreground core on the profile `default` that stops on SIGTERM (exit 0,
# after at most 5 s of disposal) or SIGINT (130). Upstream ships no unit
# (its flake dropped the donor's service unit), so this user unit is only the
# supervisor: it runs that same command, under linger from default.target
# like hc-core.service. It sets no home, profile, index or account service:
# those are the core's own defaults and its own files.
#
# ENVIRONMENT. The per-launch variables of whatever shell last fed the user
# manager are unset exactly as for hc-core.service (home/herdr-core.nix): the
# core's plugins start programs, and a Claude Code session's variables must
# not reach them.
#
# SWITCH. No X-SwitchMethod: a switch that moves the package restarts the core
# on the new one. The core holds no live work of its own; installed plugins
# come back from the profile. Revisit when a plugin keeps live work in the
# core process (the factory-floor plugin).
let
  agency = inputs.agency.packages.${pkgs.stdenv.hostPlatform.system}.agency;
in
lib.mkIf (osConfig.myFleet.has "brain") {
  home.packages = [ agency ];

  systemd.user.services.agency-core = {
    Unit = {
      Description = "agency core (profile default, home ~/.agency/core)";
      Documentation = [ "https://github.com/agency-agency/agency#run" ];
      # A core exits only when it cannot boot (a failing plugin is shown in
      # `agency tree` and the core keeps running): three failed starts in a
      # minute leave the unit failed, where the user-unit tripwire sees it.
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
