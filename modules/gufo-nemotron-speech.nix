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
      assertions = [
        {
          assertion = !cfg.useForCalls || cfg.enable;
          message = "Gufo call transcription requires services.gufo-nemotron-speech.enable.";
        }
      ];
    }
    (lib.mkIf cfg.enable {
      assertions = [
        {
          assertion = config.services.gufo.enable;
          message = "The Nemotron speech route requires the existing Gufo llama-swap supervisor.";
        }
      ];
      services.local-models.requirements.gufo-nemotron-speech = [ artifactId ];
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
              defaultGufoPublish = true;
              includePythonReference = false;
            };
          })
        ]
      );
    })
  ];
}
