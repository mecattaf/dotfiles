{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
# IBM Granite Vision 5.0 4B on AMD Loom (Tom, 2026-12-03: "granie vision with
# amd loom, yes. on nixos. ... adding models should use the regular route (NAS
# downlod, run on Strix halo as inference)"). Loom is a separate engine, so it
# is its own route module beside Gufo, registered on the same llama-swap
# endpoint like D3 and the embedder: a request naming the route loads it and
# unloads whatever else was loaded, and the idle TTL unloads it again. It is
# never resident, and it has no systemd unit and no PATH entry.
#
# loom-serve reads the borrowed Loom package directory as it is: the card
# (model.json), its .loom programs, the tokenizer, and the two GGUFs at the
# parameter/ paths the card names (lib/vision-models.json). The server never
# fetches; it does not read the card's origins or its lock. The bytes were
# verified against the catalogue at library-fetch and again at borrow.
let
  cfg = config.services.granite-vision;
  catalog = import ../lib/local-models.nix { inherit lib; };
  modelStore = import ../lib/model-store.nix { inherit catalog lib; };
  artifact = modelStore.materialized.${cfg.artifact};
  bundleCheck = import ../lib/model-bundle-check.nix { inherit lib pkgs modelStore; };
  args = [
    (lib.getExe' cfg.package "loom-serve")
    "--model=${artifact.primary}"
    "--preset=${cfg.preset}"
    # The card's Strix Halo command: active waiting for GPU completions and
    # the preset's memory pool committed up front. Its published
    # measurements use both.
    "--device=amdgpu://?completion_spin_ns=4294967295"
    "--pool_backing=fixed"
  ];
  launcher = pkgs.writeShellScript "loom-demand-${cfg.servedModelName}" ''
    set -eu
    port="$1"
    ${bundleCheck [ cfg.artifact ]}
    exec ${lib.escapeShellArgs args} --listen="127.0.0.1:$port"
  '';
in
{
  options.services.granite-vision = {
    enable = lib.mkEnableOption "the on-demand Granite Vision 5.0 4B route on AMD Loom";
    package = lib.mkOption {
      type = lib.types.package;
      default = inputs.self.packages.${pkgs.stdenv.hostPlatform.system}.hrx-loom;
      defaultText = lib.literalExpression "inputs.self.packages.\${system}.hrx-loom";
      description = "AMD Loom 0.3.0, the SDK release the card was built and measured with.";
    };
    artifact = lib.mkOption {
      type = lib.types.enum (builtins.attrNames modelStore.materialized);
      default = "granite-vision-5.0-4b-loom";
      description = "Loom package snapshot from the NAS Library catalogue; its primary file is the model.json card.";
    };
    preset = lib.mkOption {
      type = lib.types.str;
      default = "chat";
      description = "The card preset: 4 concurrent requests, 131072-token context, 4096 output tokens.";
    };
    servedModelName = lib.mkOption {
      type = lib.types.str;
      default = "granite-vision-5.0-4b";
      description = "The llama-swap route, the model name clients send to :8731.";
    };
    modelId = lib.mkOption {
      type = lib.types.str;
      default = "ibm-granite/granite-vision-5.0-4b";
      description = "The card's model.id, the only model name loom-serve answers to; llama-swap rewrites requests to it.";
    };
    idleSeconds = lib.mkOption {
      type = lib.types.ints.positive;
      default = config.services.gufo.demand.textIdleSeconds;
      defaultText = lib.literalExpression "config.services.gufo.demand.textIdleSeconds";
    };
    launcher = lib.mkOption {
      type = lib.types.package;
      readOnly = true;
      internal = true;
      description = "The script llama-swap runs with its assigned port (read by tests/gufo-demand).";
    };
  };

  config = lib.mkMerge [
    { services.granite-vision.launcher = launcher; }
    (lib.mkIf cfg.enable {
      assertions = [
        {
          assertion = config.services.gufo.enable;
          message = "The Granite Vision route shares the Gufo llama-swap supervisor; services.gufo.enable is required.";
        }
        {
          assertion =
            catalog.artifacts.${cfg.artifact}.source.layout == "snapshot"
            && catalog.artifacts.${cfg.artifact}.source.primary == "model.json";
          message = "services.granite-vision.artifact must be a Loom package snapshot whose primary file is model.json.";
        }
      ];
      services.local-models.requirements.granite-vision = [ cfg.artifact ];
      services.llama-swap.settings.models.${cfg.servedModelName} = {
        cmd = "${launcher} \${PORT}";
        # 503 until the card's programs are compiled and its weights loaded.
        checkEndpoint = "/ready";
        ttl = cfg.idleSeconds;
        useModelName = cfg.modelId;
        timeouts.responseHeader = 1200;
        capabilities = {
          "in" = [
            "text"
            "image"
          ];
          out = [ "text" ];
          context = 131072;
        };
      };
    })
  ];
}
