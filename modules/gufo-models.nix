{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
# One deployment row drives its Gufo command, proxy route, idle lifetime and
# required model-store loans. No model bytes enter Nix or move at activation.
let
  cfg = config.services.gufo;
  active = lib.filterAttrs (_: m: m.enable) cfg.models;
  catalog = import ../lib/local-models.nix { inherit lib; };
  modelStore = import ../lib/model-store.nix { inherit catalog lib; };
  artifactType = lib.types.enum (builtins.attrNames modelStore.materialized);
  dirOf = id: modelStore.materialized.${id}.directory;
  # Gufo takes a GGUF by its file, every other checkpoint by its directory.
  pathOf =
    id:
    let
      inherit (modelStore.materialized.${id}) primary;
    in
    if lib.hasSuffix ".gguf" primary then primary else builtins.dirOf primary;
  bundleCheck = import ../lib/model-bundle-check.nix { inherit lib pkgs modelStore; };
  required =
    m:
    lib.unique (
      [ m.artifact ]
      ++ m.extraArtifacts
      ++ lib.filter (x: x != null) [
        m.dflashArtifact
        m.dsparkArtifact
      ]
      ++ lib.mapAttrsToList (_: voice: voice.artifact) m.voices
    );
  voiceType = lib.types.submodule {
    options = {
      artifact = lib.mkOption { type = artifactType; };
      wav = lib.mkOption { type = lib.types.str; };
      text = lib.mkOption { type = lib.types.str; };
    };
  };
  modelType = lib.types.submodule (
    { config, name, ... }:
    let
      m = config;
    in
    {
      options = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = cfg.roster == null || lib.elem name cfg.roster;
          defaultText = lib.literalExpression "roster == null || elem name roster";
          description = "Whether this row gets its route and its loan. Follows `services.gufo.roster` unless set.";
        };
        artifact = lib.mkOption {
          type = artifactType;
          description = "Catalog artifact: the same ID used by NAS library-fetch and explicit local-models-borrow.";
        };
        modality = lib.mkOption {
          type = lib.types.enum [
            "llm"
            "tts"
            "asr"
            "image"
            "video"
            "embedding"
            "rerank"
            "decision"
          ];
          default = "llm";
        };
        servedModelName = lib.mkOption {
          type = lib.types.str;
          default = name;
          description = "Gufo's wire name; defaults to this deployment's API ID.";
        };
        idleSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default =
            if
              builtins.elem m.modality [
                "tts"
                "asr"
              ]
            then
              cfg.demand.audioIdleSeconds
            else
              cfg.demand.textIdleSeconds;
        };
        responseHeaderSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 1200;
          description = "Native llama-swap response-header timeout for this deployment.";
        };
        serve = lib.mkOption {
          type = lib.types.attrsOf lib.types.anything;
          default = { };
          description = "Arguments to upstream Gufo mkGufoServe, such as context, sessions, think and extraArgs. Artifact paths, wire identity and loopback address/port are generated.";
        };
        mmproj = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          description = "Vision sidecar relative to this deployment's artifact directory.";
        };
        imageInput = lib.mkOption {
          type = lib.types.bool;
          default = m.mmproj != null;
          defaultText = lib.literalExpression "mmproj != null";
          description = "Whether the route advertises image input. Set it for a checkpoint with its own vision tower.";
        };
        mtp = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          description = "MTP sidecar relative to this deployment's artifact directory.";
        };
        dflashArtifact = lib.mkOption {
          type = lib.types.nullOr artifactType;
          default = null;
        };
        dsparkArtifact = lib.mkOption {
          type = lib.types.nullOr artifactType;
          default = null;
        };
        extraArtifacts = lib.mkOption {
          type = lib.types.listOf artifactType;
          default = [ ];
          description = "Additional catalog artifacts required before this deployment may start.";
        };
        voices = lib.mkOption {
          type = lib.types.attrsOf voiceType;
          default = { };
        };
        command = lib.mkOption {
          type = lib.types.str;
          readOnly = true;
          internal = true;
          default = commandFor m;
          description = "The Gufo command this row runs.";
        };
      };
    }
  );
  commandFor =
    m:
    inputs.gufo.lib.${pkgs.stdenv.hostPlatform.system}.mkGufoServe (
      m.serve
      // {
        gufo = cfg.package;
        inherit (m) modality servedModelName;
        model = pathOf m.artifact;
        host = "127.0.0.1";
        port = "$GUFO_DEMAND_PORT";
        extraArgs =
          (m.serve.extraArgs or [ ])
          ++ lib.optionals (m.mmproj != null) [
            "--mmproj"
            "${dirOf m.artifact}/${m.mmproj}"
          ];
        voices = lib.mapAttrs (_: voice: {
          wav = "${dirOf voice.artifact}/${voice.wav}";
          text = "${dirOf voice.artifact}/${voice.text}";
        }) m.voices;
      }
      // lib.optionalAttrs (m.mtp != null) {
        speculative = "mtp";
        mtpModel = "${dirOf m.artifact}/${m.mtp}";
      }
      // lib.optionalAttrs (m.dflashArtifact != null) {
        speculative = "dflash2";
        dflashModel = pathOf m.dflashArtifact;
      }
      // lib.optionalAttrs (m.dsparkArtifact != null) {
        speculative = "dspark";
        dsparkModel = pathOf m.dsparkArtifact;
      }
    );
  launcher =
    id: m:
    pkgs.writeShellScript "gufo-demand-${id}" ''
      set -eu
      GUFO_DEMAND_PORT="$1"
      ${bundleCheck (required m)}
      exec ${m.command}
    '';
in
{
  options.services.gufo.roster = lib.mkOption {
    type = lib.types.nullOr (lib.types.listOf lib.types.str);
    default = null;
    example = [ "qwen3.8-flash-next" ];
    description = "API model IDs this host serves and borrows, out of `services.gufo.models`. Null selects every row; an empty list none.";
  };
  options.services.gufo.models = lib.mkOption {
    type = lib.types.attrsOf modelType;
    default = { };
    description = "Declarative Gufo deployments, keyed by API model ID. Each row generates a llama-swap route and its complete wanted artifact set. The existing default/alternate/audio declarations seed the initial roster.";
  };
  config = lib.mkIf cfg.enable {
    services.local-models.requirements.gufo = (
      lib.unique (lib.concatMap required (builtins.attrValues active))
    );
    services.llama-swap.settings.models = lib.mapAttrs (
      id: m:
      {
        cmd = "${launcher id m} \${PORT}";
        checkEndpoint = "/ready";
        ttl = m.idleSeconds;
        timeouts.responseHeader = m.responseHeaderSeconds;
      }
      # Matching ASR IDs require no multipart-body rewrite. Preserve existing
      # text/other-modality behavior and explicit aliases.
      // lib.optionalAttrs (m.modality != "asr" || m.servedModelName != id) {
        useModelName = m.servedModelName;
      }
      // lib.optionalAttrs (m.modality == "llm") {
        capabilities = {
          "in" = [ "text" ] ++ lib.optional m.imageInput "image";
          out = [ "text" ];
          tools = true;
        }
        // lib.optionalAttrs (m.serve ? context) { context = m.serve.context; };
      }
    ) active;
    assertions = [
      (
        let
          unknown = lib.subtractLists (builtins.attrNames cfg.models) (lib.toList cfg.roster);
        in
        {
          assertion = cfg.roster == null || unknown == [ ];
          message = "services.gufo.roster names no row of services.gufo.models: ${toString unknown}. Rows: ${toString (builtins.attrNames cfg.models)}.";
        }
      )
    ]
    ++ lib.mapAttrsToList (id: m: {
      assertion =
        builtins.length (
          lib.filter (x: x) [
            (m.mtp != null)
            (m.dflashArtifact != null)
            (m.dsparkArtifact != null)
          ]
        ) <= 1;
      message = "Gufo deployment ${id} may choose only one speculative backend.";
    }) cfg.models;
  };
}
