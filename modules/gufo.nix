{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.gufo;
  artifactsOf =
    m:
    [ m.artifact ]
    ++ lib.filter (a: a != null) [
      m.dflashArtifact
      m.dsparkArtifact
    ];

  apiIdOf =
    name: m: if lib.hasSuffix "-q8" name then "${m.servedModelName}-q8" else m.servedModelName;
  # Compatibility defaults for the established default/alternate declarations.
  # Generic deployment rendering and required loans live in gufo-models.nix.
  defaultModels =
    lib.mapAttrs' (
      name: m:
      lib.nameValuePair (apiIdOf name m) {
        inherit (m)
          artifact
          servedModelName
          mmproj
          mtp
          dflashArtifact
          dsparkArtifact
          ;
        serve = { inherit (m) sessions context extraArgs; };
      }
    ) ({ flash = cfg.llm; } // cfg.alternates)
    // {
      "qwen3-tts-12hz-1.7b-base" = {
        modality = "tts";
        inherit (cfg.tts) artifact voices;
      };
      "qwen3-asr-1.7b" = {
        modality = "asr";
        inherit (cfg.asr) artifact;
      };
      "Qwen-Image-2.1" = {
        modality = "image";
        inherit (cfg.image) artifact;
      };
    };

  alternateNames = builtins.attrNames cfg.alternates;
  unitOf = name: if name == "flash" then "gufo-llm.service" else "gufo-llm-${name}.service";
  textUnits = map unitOf ([ "flash" ] ++ alternateNames);
  waitReady =
    port: path:
    pkgs.writeShellScript "gufo-wait-ready" ''
      until ${pkgs.curl}/bin/curl -fsS -o /dev/null "http://127.0.0.1:${toString port}${path}"; do
        sleep 5
      done
    '';

  gufoSwitch = pkgs.writeShellApplication {
    name = "gufo-switch";
    runtimeInputs = [
      pkgs.systemd
      pkgs.curl
    ];
    text = ''
      choice=''${1:-}
      case "$choice" in
        ${lib.concatStringsSep " | " ([ "flash" ] ++ alternateNames ++ [ "off" ])}) ;;
        *)
          echo "usage: gufo-switch <${
            lib.concatStringsSep "|" ([ "flash" ] ++ alternateNames ++ [ "off" ])
          }>" >&2
          echo "Warm the named model through llama-swap (cold load: minutes); off stops the endpoint and its models." >&2
          exit 64
          ;;
      esac
      if [ "$choice" = off ]; then
        systemctl stop llama-swap.service ${lib.escapeShellArgs textUnits}
        exit 0
      fi
      case "$choice" in
        flash) model=${lib.escapeShellArg cfg.llm.servedModelName} ;;
        ${lib.concatStringsSep "\n" (
          lib.mapAttrsToList (
            name: m: "${lib.escapeShellArg name}) model=${lib.escapeShellArg (apiIdOf name m)} ;;"
          ) cfg.alternates
        )}
      esac
      systemctl start llama-swap.service
      ${waitReady cfg.port "/health"}
      curl --fail --silent --show-error --max-time 1200 "http://127.0.0.1:${toString cfg.port}/upstream/$model/ready"

    '';
  };
in
{
  imports = [
    ./gufo-options.nix
    ./gufo-models.nix
  ];

  config = lib.mkIf cfg.enable {
    services.gufo.models = lib.mapAttrs (
      _: row:
      lib.mapAttrs (
        key: value: if key == "serve" then lib.mapAttrs (_: lib.mkDefault) value else lib.mkDefault value
      ) row
    ) defaultModels;

    assertions = [
      {
        # Optional bundles are checked only when started.
        assertion = lib.all (a: lib.elem a config.services.local-models.artifacts) (artifactsOf cfg.llm);
        message = "The resident Gufo model's artifacts (services.gufo.llm) must be in this host's services.local-models.artifacts.";
      }
      {
        assertion = !(cfg.alternates ? flash) && !(cfg.alternates ? off);
        message = "services.gufo.alternates may not be named `flash` (the primary) or `off` (gufo-switch's stop verb).";
      }
    ];

    services.llama-swap = {
      enable = true;
      package = import ../pkgs/llama-swap.nix {
        inherit lib;
        llama-swap = pkgs.llama-swap.override { withUI = false; };
      };
      listenAddress = cfg.host;
      inherit (cfg) port;
      openFirewall = false;
      settings = {
        healthCheckTimeout = 1200;
        logLevel = "info";
        logTimeFormat = "rfc3339";
        logToStdout = "both";
        captureBuffer = 0;
        performance.disabled = true;
        startPort = cfg.demand.startPort;
        unloadTimeout = 90;
        # No preload hooks or custom groups: the upstream default swaps one
        # backend at a time, including across text, speech and image routes.
      };
    };

    systemd.services = import ./gufo-units.nix {
      inherit
        lib
        pkgs
        cfg
        textUnits
        unitOf
        waitReady
        artifactsOf
        ;
    };

    environment.systemPackages = [
      cfg.package
      gufoSwitch
    ];

    networking.firewall.interfaces = lib.mkIf cfg.openLanPort {
      ${cfg.lanInterface}.allowedTCPPorts = [ cfg.port ];
    };
  };
}
