{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.gufo-nemotron-speech;
  catalog = import ../lib/local-models.nix { inherit lib; };
  modelStore = import ../lib/model-store.nix { inherit catalog lib; };
  artifactId = "nemotron-3.5-transcribe-iq4-nl-reference";
  artifact = modelStore.materialized.${artifactId};
  source = catalog.artifacts.${artifactId}.source;
  servedModel = "nemotron-3.5-transcribe";
  endpoint = "http://127.0.0.1:${toString config.services.gufo.port}";
  revision = "${cfg.package}|${source.hfUrl}@${source.revision}";
  bundleCheck = import ../lib/model-bundle-check.nix { inherit lib pkgs modelStore; };
  command = inputs.gufo.lib.${pkgs.stdenv.hostPlatform.system}.mkGufoServe {
    gufo = cfg.package;
    modality = "asr";
    provider = "nemotron-transcribe";
    model = artifact.primary;
    servedModelName = servedModel;
    host = "127.0.0.1";
    port = "$GUFO_DEMAND_PORT";
    context = 73728;
    maxRequestBytes = 536870912;
  };
  microsoftDraftId = "vibevoice-asr-dflash2-bf16-reference";
  microsoftDraft = modelStore.materialized.${microsoftDraftId};
  microsoftDraftSource = catalog.artifacts.${microsoftDraftId}.source;
  microsoftProfiles = {
    offline = {
      artifact = "vibevoice-asr-hf-reference";
      servedModelName = "vibevoice-asr";
      provider = "vibevoice-asr";
    };
    streaming = {
      artifact = "vibevoice-asr-streaming-7b-bf16";
      servedModelName = "vibevoice-asr-streaming-7b";
      provider = "vibevoice-asr-streaming";
    };
  };
  microsoftRevision =
    name: profile:
    let
      mode = cfg.microsoft.${name};
      checkpoint = catalog.artifacts.${profile.artifact}.source;
    in
    "${cfg.package}|${checkpoint.hfUrl}@${checkpoint.revision}|context=${toString mode.context}"
    + "|attention=${if name == "offline" then mode.attentionMode else "eager"}:native-hip"
    + "|noise=${if name == "offline" then mode.noiseMode else "sample"}:seed=${toString mode.noiseSeed}"
    + "|draft=${
      if name == "offline" && mode.useDraft then
        "${microsoftDraftSource.hfUrl}@${microsoftDraftSource.revision}"
      else
        "none"
    }";
  microsoftOptions =
    name: defaults:
    {
      enable = lib.mkEnableOption "the optional native Microsoft ${name} ASR route (quality qualification is separate)";
      context = lib.mkOption {
        type = lib.types.ints.between 2 131072;
        default = defaults.context;
        description = "Native provider context capacity; changing it requires separate task qualification.";
      };
      noiseSeed = lib.mkOption {
        type = lib.types.ints.unsigned;
        default = defaults.seed;
        description = "Native acoustic VAE sampling seed; recorded in this profile's revision.";
      };
      revision = lib.mkOption {
        type = lib.types.str;
        readOnly = true;
        internal = true;
        description = "Configured package/checkpoint/mode identity for explicit client cache receipts; not execution proof.";
      };
    }
    // lib.optionalAttrs (name == "offline") {
      useDraft = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Use the compatible BF16 DFlash2 drafter with native full-vocabulary target verification; requires AOTriton. No draft is borrowed while the route is disabled.";
      };
      attentionMode = lib.mkOption {
        type = lib.types.enum [
          "eager"
          "math"
          "aotriton"
        ];
        default = "aotriton";
        description = "Actual native offline attention selector. Mean plus AOTriton passed the bounded primary fixture; broader gates remain separate. The Streaming profile retains its measured eager default.";
      };
      noiseMode = lib.mkOption {
        type = lib.types.enum [
          "sample"
          "mean"
        ];
        default = "mean";
        description = "Official deterministic encoder mean (the bounded qualified configuration), or original acoustic VAE sampling for explicit comparison.";
      };
    };
  launcher = pkgs.writeShellScript "gufo-demand-nemotron-speech" ''
    set -eu
    GUFO_DEMAND_PORT="$1"
    ${bundleCheck [ artifactId ]}
    exec ${command}
  '';
in
{
  options.services.gufo-nemotron-speech = {
    enable = lib.mkEnableOption "the on-demand native Gufo Nemotron speech route (pending qualification)";
    package = lib.mkOption {
      type = lib.types.package;
      default = inputs.self.packages.${pkgs.stdenv.hostPlatform.system}.gufo-call-diarization;
      defaultText = lib.literalExpression "inputs.self.packages.\${system}.gufo-call-diarization";
    };
    useForCalls = lib.mkEnableOption "Gufo whole-recording transcription and qualified publication after calls";
    microsoft = {
      offline = microsoftOptions "offline" {
        context = 73728;
        seed = 0;
      };
      streaming = microsoftOptions "streaming" {
        context = 65536;
        seed = 42;
      };
    };
    command = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      internal = true;
      description = "Native command used by the existing llama-swap supervisor.";
    };
  };

  config = lib.mkMerge [
    {
      services.gufo-nemotron-speech.command = command;
      services.gufo-nemotron-speech.microsoft = lib.mapAttrs (name: profile: {
        revision = microsoftRevision name profile;
      }) microsoftProfiles;
      assertions = [
        {
          assertion = !cfg.useForCalls || cfg.enable;
          message = "Gufo call transcription requires services.gufo-nemotron-speech.enable.";
        }
        {
          assertion =
            !cfg.microsoft.offline.enable
            || !cfg.microsoft.offline.useDraft
            || cfg.microsoft.offline.attentionMode == "aotriton";
          message = "Microsoft offline DFlash2 requires attentionMode = aotriton; disable useDraft for target-only comparison modes.";
        }
      ]
      ++ lib.mapAttrsToList (name: _: {
        assertion = !cfg.microsoft.${name}.enable || cfg.enable;
        message = "The Microsoft ${name} route requires the existing call-diarization bundle opt-in.";
      }) microsoftProfiles;
    }
    (lib.mkIf cfg.enable {
      assertions = [
        {
          assertion = config.services.gufo.enable;
          message = "The Nemotron speech route requires the existing Gufo llama-swap supervisor.";
        }
      ];
      services.local-models.requirements.gufo-nemotron-speech = [ artifactId ];
      # Both optional vendors use the existing deployment renderer, selected
      # bundle metadata and the same default max-one llama-swap supervisor.
      # These rows never select a Microsoft default for calls/publication.
      services.gufo.models = lib.mapAttrs' (
        name: profile:
        let
          mode = cfg.microsoft.${name};
        in
        lib.nameValuePair profile.servedModelName {
          inherit (profile) artifact servedModelName;
          modality = "asr";
          extraArtifacts = lib.optionals (name == "offline" && mode.useDraft) [ microsoftDraftId ];
          idleSeconds = 120;
          responseHeaderSeconds = 3600;
          serve = {
            gufoPackage = cfg.package;
            inherit (profile) provider;
            inherit (mode) context;
            maxRequestBytes = 536870912;
            vibevoiceNoiseSeed = mode.noiseSeed;
            vibevoiceAttentionMode = if name == "offline" then mode.attentionMode else "eager";
          }
          // lib.optionalAttrs (name == "offline") {
            vibevoiceNoiseMode = mode.noiseMode;
          }
          // lib.optionalAttrs (name == "offline" && mode.useDraft) {
            vibevoiceDraft = microsoftDraft.primary;
          };
        }
      ) (lib.filterAttrs (name: _: cfg.microsoft.${name}.enable) microsoftProfiles);
      # v240 parses uploads on a request copy. Its native request boundary must
      # release multipart spill files after forwarding, including failed calls.
      services.llama-swap.package = lib.mkForce (
        import ../pkgs/llama-swap-multipart.nix {
          llama-swap = pkgs.llama-swap.override { withUI = false; };
        }
      );
      services.llama-swap.settings.models.${servedModel} = {
        cmd = "${launcher} \${PORT}";
        checkEndpoint = "/ready";
        ttl = 120;
        # The request and backend already use the identical model ID. Avoid
        # multipart rewriting; llama-swap forwards the uploaded bytes as-is.
        timeouts.responseHeader = 3600;
      };
      nixpkgs.overlays = lib.mkIf cfg.useForCalls (
        lib.mkAfter [
          (_final: prev: {
            call-diarize = prev.call-diarize.override {
              defaultAsrBackend = "gufo";
              defaultAsrEndpoint = endpoint;
              defaultAsrRevision = revision;
              defaultAsrModelRevisions = {
                ${servedModel} = revision;
              }
              // lib.mapAttrs' (
                name: profile: lib.nameValuePair profile.servedModelName cfg.microsoft.${name}.revision
              ) (lib.filterAttrs (name: _: cfg.microsoft.${name}.enable) microsoftProfiles);
              defaultGufoPublish = true;
              includePythonReference = false;
            };
          })
        ]
      );
    })
  ];
}
