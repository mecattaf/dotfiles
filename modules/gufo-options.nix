{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.gufo;
  llmType = lib.types.submodule {
    options = {
      artifact = lib.mkOption {
        type = lib.types.str;
        description = "Catalog artifact holding the target model (its primary file is passed as --model).";
      };
      servedModelName = lib.mkOption {
        type = lib.types.str;
        description = ''
          The one model id this server answers to (--served-model-name). Gufo
          answers 404 to a text request naming any other id, so every caller
          must send exactly this.
        '';
      };
      mmproj = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Vision projector, relative to the artifact directory (--mmproj).";
      };
      mtp = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "MTP predictor, relative to the artifact directory (--speculative mtp --mtp-model).";
      };
      dflashArtifact = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Catalog artifact of a DFlash2 draft (--speculative dflash2 --dflash-model).";
      };
      dsparkArtifact = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Catalog artifact of a DSpark support model (--speculative dspark --dspark-model).";
      };
      sessions = lib.mkOption {
        type = lib.types.ints.positive;
        default = 2;
        description = "Execution session pool (--sessions): concurrent requests, each with its own state.";
      };
      context = lib.mkOption {
        type = lib.types.ints.unsigned;
        default = 32768;
        description = "Context per session (--context); 0 is the model's native context. Admission reserves it up front.";
      };
      extraArgs = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
      };
    };
  };
in
{
  options.services.gufo = {
    enable = lib.mkEnableOption "Gufo, the local inference engine (one systemd unit per model)";

    package = lib.mkOption {
      type = lib.types.package;
      default = inputs.gufo.packages.${pkgs.stdenv.hostPlatform.system}.release;
      defaultText = lib.literalExpression "inputs.gufo.packages.\${system}.release";
      description = "The gfx1151 gufo build.";
    };

    autoStart = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Whether the lightweight llama-swap endpoint starts at boot. Models load only on demand.";
    };

    host = lib.mkOption {
      type = lib.types.str;
      default = "0.0.0.0";
      description = "Listen address of the text server; the firewall below decides who reaches it.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8731;
      description = "The fleet API port, owned by llama-swap or an explicitly selected direct-mode service.";
    };

    lanInterface = lib.mkOption {
      type = lib.types.str;
      default = "enp191s0";
      description = "The only interface the unauthenticated text API is admitted on.";
    };

    openLanPort = lib.mkOption {
      type = lib.types.bool;
      default = cfg.autoStart;
      defaultText = lib.literalExpression "config.services.gufo.autoStart";
      description = "Whether to admit `port` on `lanInterface` (the host is the fleet's endpoint). Loopback is never filtered.";
    };

    demand = {
      textIdleSeconds = lib.mkOption {
        type = lib.types.ints.positive;
        default = 600;
        description = "Unload idle text/image models after this many seconds. In-flight requests prevent unload.";
      };
      audioIdleSeconds = lib.mkOption {
        type = lib.types.ints.positive;
        default = 120;
        description = "Unload idle Gufo TTS/ASR models after this many seconds.";
      };
      startPort = lib.mkOption {
        type = lib.types.port;
        default = 18731;
        description = "First private loopback backend port assigned by llama-swap; never opened in the firewall.";
      };
    };

    llm = lib.mkOption {
      type = llmType;
      default = {
        artifact = "qwen38-flash-next-gguf";
        servedModelName = "qwen3.8-flash-next";
        mmproj = "mmproj-BF16.gguf";
        mtp = "MTP/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf";
        sessions = 1;
        context = 102400;
        extraArgs = [
          "--think"
          "off"
          "--cache-ram-bytes"
          "1073741824"
          "--max-tokens"
          "16384"
          "--max-pending"
          "8"
          "--request-timeout-ms"
          "1200000"
          "--stall-timeout-ms"
          "180000"
        ];
      };
      description = "The default text model, demand-loaded through llama-swap.";
    };

    alternates = lib.mkOption {
      type = lib.types.attrsOf llmType;
      default = { };
      description = ''
        Other text models, one unit each (gufo-llm-<name>.service), on the
        same port, never resident together with the primary or each other.
        API model IDs select them through llama-swap; `gufo-switch` explicitly warms a model.
      '';
    };

    tts = {
      artifact = lib.mkOption {
        type = lib.types.str;
        default = "qwen3-tts-12hz-1.7b-base";
      };
      port = lib.mkOption {
        type = lib.types.port;
        default = 8735;
      };
      voices = lib.mkOption {
        type = lib.types.attrsOf (
          lib.types.submodule {
            options = {
              artifact = lib.mkOption { type = lib.types.str; };
              wav = lib.mkOption { type = lib.types.str; };
              text = lib.mkOption { type = lib.types.str; };
            };
          }
        );
        default = { };
        description = "Reference voices (--voice NAME=WAV --voice-text NAME=TXT), paths relative to the voice artifact.";
      };
    };

    asr = {
      artifact = lib.mkOption {
        type = lib.types.str;
        default = "qwen3-asr-1.7b";
      };
      port = lib.mkOption {
        type = lib.types.port;
        default = 8736;
      };
    };

    image = {
      artifact = lib.mkOption {
        type = lib.types.str;
        default = "qwen-image-2.1";
      };
      port = lib.mkOption {
        type = lib.types.port;
        default = 8737;
      };
    };
  };
}
