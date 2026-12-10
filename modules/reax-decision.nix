{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
# REAX-1.4 member-resident decision ensemble (reax 0.1.0, provider reax14) as
# one on-demand llama-swap route, like the other Gufo models. Disabled by
# default and enabled on no host. Unload is process exit under the llama-swap
# ttl; the route changes no platform profile and no power setting.
# The weights are the pinned decisionmodels/REAX-1.4 release, placed at
# `modelRoot` by the operator (an explicit step, as with the other loans); the
# extension is installed into `extensionsDir` with `gufo extension install`.
# See pkgs/gufo-extensions/reax/docs/FLEET.md.
let
  cfg = config.services.reax-decision;
  profilePath = "${cfg.modelRoot}/${cfg.profile}";
  command = lib.escapeShellArgs (
    [
      (lib.getExe' cfg.package "gufo")
      "serve"
      "--host"
      "127.0.0.1"
      "--port"
      "$REAX_DEMAND_PORT"
      "decision"
      "--model"
      profilePath
      "--served-model-name"
      cfg.servedModelName
    ]
    ++ cfg.extraArgs
  );
  # escapeShellArgs would quote the port variable; substitute it back.
  rendered = builtins.replaceStrings [ "'$REAX_DEMAND_PORT'" ] [ "\"$REAX_DEMAND_PORT\"" ] command;
  launcher = pkgs.writeShellScript "reax-decision-demand" ''
    set -eu
    REAX_DEMAND_PORT="$1"
    export GUFO_EXTENSIONS_DIR=${lib.escapeShellArg cfg.extensionsDir}
    test -r ${lib.escapeShellArg profilePath} || {
      echo "reax-decision: ${profilePath} is missing; place the REAX-1.4 release first" >&2
      exit 1
    }
    exec ${rendered}
  '';
in
{
  options.services.reax-decision = {
    enable = lib.mkEnableOption "the on-demand REAX-1.4 decision route (reax extension, member-resident)";
    package = lib.mkOption {
      type = lib.types.package;
      default = inputs.gufo.packages.${pkgs.stdenv.hostPlatform.system}.release;
      defaultText = lib.literalExpression "inputs.gufo.packages.\${system}.release";
      description = "Gufo 0.41 engine; the reax extension is loaded from extensionsDir, not compiled in.";
    };
    extensionsDir = lib.mkOption {
      type = lib.types.path;
      default = "/var/lib/gufo-extensions";
      description = "Extension store holding `gufo extension install`ed reax 0.1.0. Must be readable by the llama-swap service.";
    };
    modelRoot = lib.mkOption {
      type = lib.types.path;
      default = "/var/lib/local-models/reax-1.4";
      description = "Directory with the REAX-1.4 release (part-utopia, part-karpo, part-d3-ultra and the native profile).";
    };
    profile = lib.mkOption {
      type = lib.types.str;
      default = "reax14-native-reference.json";
      description = "Native profile file below modelRoot passed as --model.";
    };
    servedModelName = lib.mkOption {
      type = lib.types.str;
      default = "reax14";
      description = "llama-swap route and Gufo --served-model-name.";
    };
    idleSeconds = lib.mkOption {
      type = lib.types.ints.positive;
      default = 600;
      description = "llama-swap ttl; the process, and with it every resident weight, exits after this idle time.";
    };
    extraArgs = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "Further `gufo serve decision` flags, rendered after the generated ones.";
    };
    command = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      internal = true;
      description = "The rendered `gufo serve decision` command the launcher execs (read by tests/reax-demand).";
    };
  };
  config = lib.mkMerge [
    { services.reax-decision.command = rendered; }
    (lib.mkIf cfg.enable {
      assertions = [
        {
          assertion = config.services.llama-swap.enable;
          message = "reax-decision registers in the llama-swap supervisor; services.llama-swap.enable is required.";
        }
      ];
      services.llama-swap.settings.models.${cfg.servedModelName} = {
        cmd = "${launcher} \${PORT}";
        checkEndpoint = "/ready";
        ttl = cfg.idleSeconds;
        useModelName = cfg.servedModelName;
        timeouts.responseHeader = 1200;
      };
    })
  ];
}
