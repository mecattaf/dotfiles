# Home Manager module for pods-linux (AirPods events and hands-free typing).
# DRAFT, OFF BY DEFAULT. Adapted from pods-linux's nix/module.nix; see
# docs/pods-linux.md.
#
# Speech input is OUT (Tom, 2026-09-30; AGENTS.md). Nothing here enables a
# dictation service: services.pods-linux.enable defaults to false, no host
# sets it, and the flake's dictation asserts are unchanged. Turning it on
# needs Tom to lift that rule first.
#
# pods-linux is a private repository and is not a flake input. `package`
# defaults to null and must be given when the service is enabled, so
# evaluating this module never fetches pods-linux.
#
# Shaped after pods' own module, services.pods (superultrainc/pods
# packaging/nix/home-manager.nix), so the two can sit side by side. pods is not
# a flake input either and services.pods is not imported here; home/home.nix
# imports this module only so its options exist, disabled. WirePlumber
# settings are NixOS system options and are not part of this module.
{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.services.pods-linux;
  toml = pkgs.formats.toml { };
  configFile = toml.generate "pods-linux-config.toml" cfg.settings;
  usesPods = cfg.backend == "pods";
  podsEnabled = config.services.pods.enable or false;
in
{
  options.services.pods-linux = {
    enable = lib.mkEnableOption "the pods-linux AirPods and hands-free typing user service (draft; needs Tom to lift the 2026-09-30 speech-input rule)";

    package = lib.mkOption {
      type = lib.types.nullOr lib.types.package;
      default = null;
      description = ''
        pods-linux package to install and run. There is no default: the
        repository is private and is deliberately not a flake input. Required
        when {option}`services.pods-linux.enable` is true.
      '';
    };

    backend = lib.mkOption {
      type = lib.types.enum [
        "pods"
        "aap"
        "fake"
      ];
      default = "pods";
      description = ''
        Which process owns the AirPods link. `pods` is a client of the pods
        daemon (`services.pods`, unit `podsd.service`), and this service
        starts after it. `aap` opens the AAP link itself and needs
        `settings.address`; pods must not run then, as only one process may
        own the link. `fake` is for demos.
      '';
    };

    settings = lib.mkOption {
      type = toml.type;
      default = { };
      example = lib.literalExpression ''
        {
          press.long = "none";
          dictation = {
            confirm = "auto";
            timeout_s = 0;
            inject = "domicile";
            source = "auto";
          };
          asr.kind = "mock";
        }
      '';
      description = ''
        Written to {file}`$XDG_CONFIG_HOME/pods-linux/config.toml`. Keys are
        those of pods-linux's `src/pods_linux/config.py`; an unknown key stops
        the daemon. `backend` is set from {option}`services.pods-linux.backend`.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.package != null;
        message = "services.pods-linux.enable needs services.pods-linux.package: pods-linux is private and not a flake input, so there is no default package.";
      }
      {
        assertion = !(cfg.backend == "aap" && podsEnabled);
        message = ''services.pods-linux.backend = "aap" opens the AirPods link itself; disable services.pods, which owns it otherwise.'';
      }
    ];
    warnings = lib.optional (usesPods && !podsEnabled) ''services.pods-linux.backend = "pods" needs the pods daemon (podsd.service); services.pods is not enabled here.'';

    services.pods-linux.settings.backend = cfg.backend;

    home.packages = lib.optional (cfg.package != null) cfg.package;
    xdg.configFile."pods-linux/config.toml".source = configFile;

    systemd.user.services.pods-linux = {
      Unit = {
        Description = "pods-linux AirPods events and hands-free typing";
        # Typing and the focus guard need the Wayland session, as podsd's
        # AAP link needs BlueZ and the session bus.
        After = [ "graphical-session.target" ] ++ lib.optional usesPods "podsd.service";
        PartOf = [ "graphical-session.target" ];
        # pods' module links podsd.service into ~/.config/systemd/user, so
        # this name resolves when services.pods is enabled.
        Wants = lib.optional usesPods "podsd.service";
        X-Restart-Triggers = [ "${configFile}" ];
      };
      Service = {
        Type = "simple";
        ExecStart = "${lib.getExe cfg.package} daemon";
        Restart = "on-failure";
        RestartSec = 5;
        # Restart and hardening are a subset of pods' podsd.service, plus
        # AF_INET/AF_INET6 for an OpenAI-compatible ASR server
        # (asr.kind = "openai").
        # TODO: confirm wtype, wl-copy, pw-record and `domicile list-windows`
        # still work under it on the seat.
        UMask = "0077";
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        # The control socket, and the Wayland, PipeWire and D-Bus sockets the
        # helpers connect to, all live under %t.
        ReadWritePaths = [ "%t" ];
        PrivateTmp = true;
        NoNewPrivileges = true;
        LockPersonality = true;
        RestrictAddressFamilies = [
          "AF_UNIX"
          "AF_BLUETOOTH"
          "AF_INET"
          "AF_INET6"
        ];
      };
      Install.WantedBy = [ "graphical-session.target" ];
    };
  };
}
