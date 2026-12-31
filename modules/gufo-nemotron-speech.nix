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
  # Microsoft VibeVoice-ASR from its own extension, the explicit alternative.
  offline = cfg.microsoft.offline;
  offlineModel = "vibevoice-asr";
  offlineArtifact = "vibevoice-asr-hf-reference";
  offlineSource = catalog.artifacts.${offlineArtifact}.source;
  draftId = "vibevoice-asr-dflash2-bf16-reference";
  draftSource = catalog.artifacts.${draftId}.source;
  offlineRevision =
    "${offline.package}|${offlineSource.hfUrl}@${offlineSource.revision}|context=${toString offline.context}"
    + "|attention=${offline.attentionMode}:native-hip"
    + "|noise=${offline.noiseMode}:seed=${toString offline.noiseSeed}"
    + "|draft=${if offline.useDraft then "${draftSource.hfUrl}@${draftSource.revision}" else "none"}";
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
      description = "Gufo with the published call_diarization extension.";
    };
    useForCalls = lib.mkEnableOption "Gufo whole-recording transcription and qualified publication after calls";
    microsoft.offline = {
      enable = lib.mkEnableOption "the optional native Microsoft VibeVoice-ASR route (quality qualification is separate)";
      package = lib.mkOption {
        type = lib.types.package;
        default = inputs.self.packages.${pkgs.stdenv.hostPlatform.system}.gufo-vibevoice-asr;
        defaultText = lib.literalExpression "inputs.self.packages.\${system}.gufo-vibevoice-asr";
        description = "Gufo with the published vibevoice_asr extension.";
      };
      context = lib.mkOption {
        type = lib.types.ints.between 2 131072;
        default = 73728;
        description = "Native provider context capacity; changing it requires separate task qualification.";
      };
      noiseSeed = lib.mkOption {
        type = lib.types.ints.unsigned;
        default = 0;
        description = "Native acoustic VAE sampling seed; recorded in this profile's revision.";
      };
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
        description = "Actual native attention selector. Mean plus AOTriton passed the bounded primary fixture; broader gates remain separate.";
      };
      noiseMode = lib.mkOption {
        type = lib.types.enum [
          "sample"
          "mean"
        ];
        default = "mean";
        description = "Official deterministic encoder mean (the bounded qualified configuration), or original acoustic VAE sampling for explicit comparison.";
      };
      revision = lib.mkOption {
        type = lib.types.str;
        readOnly = true;
        internal = true;
        description = "Configured package/checkpoint/mode identity for explicit client cache receipts; not execution proof.";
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
      services.gufo-nemotron-speech.microsoft.offline.revision = offlineRevision;
      assertions = [
        {
          assertion = !cfg.useForCalls || cfg.enable;
          message = "Gufo call transcription requires services.gufo-nemotron-speech.enable.";
        }
        {
          assertion = !offline.enable || !offline.useDraft || offline.attentionMode == "aotriton";
          message = "Microsoft offline DFlash2 requires attentionMode = aotriton; disable useDraft for target-only comparison modes.";
        }
        {
          assertion = !offline.enable || cfg.enable;
          message = "The Microsoft offline route requires services.gufo-nemotron-speech.enable.";
        }
      ];
    }
    # With the call route off, call-diarize still talks to this endpoint only.
    # Its package default is the older Python reference, which would put ROCm
    # and PyTorch in the host closure; `.#call-diarize-reference`
    # keeps that one.
    (lib.mkIf (config.services.gufo.enable && !cfg.useForCalls) {
      nixpkgs.overlays = lib.mkAfter [
        (_final: prev: {
          call-diarize = prev.call-diarize.override {
            defaultAsrBackend = "gufo";
            defaultAsrEndpoint = endpoint;
            includePythonReference = false;
          };
        })
      ];
    })
    (lib.mkIf cfg.enable {
      assertions = [
        {
          assertion = config.services.gufo.enable;
          message = "The Nemotron speech route requires the existing Gufo llama-swap supervisor.";
        }
      ];
      services.local-models.requirements.gufo-nemotron-speech = [ artifactId ];
      # The optional Microsoft route uses the existing deployment renderer and
      # the same default max-one llama-swap supervisor. It never becomes the
      # default for calls or publication.
      services.gufo.models = lib.mkIf offline.enable {
        ${offlineModel} = {
          # Its own switch selects it, not services.gufo.roster.
          enable = true;
          artifact = offlineArtifact;
          servedModelName = offlineModel;
          modality = "asr";
          extraArtifacts = lib.optionals offline.useDraft [ draftId ];
          idleSeconds = 120;
          responseHeaderSeconds = 3600;
          serve = {
            gufoPackage = offline.package;
            provider = "vibevoice-asr";
            inherit (offline) context;
            maxRequestBytes = 536870912;
            vibevoiceNoiseSeed = offline.noiseSeed;
            vibevoiceNoiseMode = offline.noiseMode;
            vibevoiceAttentionMode = offline.attentionMode;
          }
          // lib.optionalAttrs offline.useDraft {
            vibevoiceDraft = modelStore.materialized.${draftId}.primary;
          };
        };
      };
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
              // lib.optionalAttrs offline.enable { ${offlineModel} = offline.revision; };
              defaultGufoPublish = true;
              includePythonReference = false;
            };
          })
        ]
      );
    })
  ];
}
