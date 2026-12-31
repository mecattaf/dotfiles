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
        # Optional bundles are checked only when started. A roster without the
        # text model has nothing resident to check.
        assertion =
          !cfg.models.${cfg.llm.servedModelName}.enable
          || lib.all (a: lib.elem a config.services.local-models.artifacts) (artifactsOf cfg.llm);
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
      # `llama-swap -validate` needs store.path's directory to be writable,
      # which no build sandbox is. system.checks below keeps the validation.
      validateConfigFile = false;
      settings = {
        healthCheckTimeout = 1200;
        logLevel = "info";
        logTimeFormat = "rfc3339";
        logToStdout = "both";
        # One row per metered request: model, status, duration and token
        # counts, read through /api/metrics/*. Prompt and response bodies stay
        # out (captureBuffer = 0). Without a path the store lives in memory,
        # keeps 1000 rows and is lost at every restart; the file is never
        # pruned. StateDirectory in gufo-units.nix makes it writable, and
        # DynamicUser keeps it under /var/lib/private.
        store.path = "/var/lib/llama-swap/activity.sqlite";
        captureBuffer = 0;
        # GPU, memory and CPU readings stay on (the upstream default): the last
        # hour, on /metrics and /api/performance. The amdgpu reader uses sysfs
        # and pauses while no model is loaded.
        startPort = cfg.demand.startPort;
        unloadTimeout = 90;
        # No preload hooks or custom groups: the upstream default swaps one
        # backend at a time, including across text, speech and image routes.
      };
    };

    # The module's own validation, run on a copy whose store sits in the
    # build directory.
    system.checks = [
      (pkgs.runCommandLocal "llama-swap-config-validated"
        {
          nativeBuildInputs = [ config.services.llama-swap.package ];
          configFile = (pkgs.formats.yaml { }).generate "llama-swap-config.yaml" (
            lib.recursiveUpdate config.services.llama-swap.settings { store.path = "@store@"; }
          );
        }
        ''
          substitute "$configFile" config.yaml --replace-fail @store@ "$PWD/activity.sqlite"
          llama-swap -validate -config config.yaml
          touch "$out"
        ''
      )
    ];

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
