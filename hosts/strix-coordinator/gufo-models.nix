{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
# How each model in ./models.nix is served. A row here loads nothing and
# borrows nothing until ./models.nix names it.
let
  packages = inputs.self.packages.${pkgs.stdenv.hostPlatform.system};
  catalog = import ../../lib/local-models.nix { inherit lib; };
  inherit (import ../../lib/model-store.nix { inherit catalog lib; }) materialized;
  # The large text models: Flash-Next's context and limits, with room in RAM
  # to keep a long conversation.
  large = {
    sessions = 1;
    context = 102400;
    maxTokens = 16384;
    maxPending = 8;
    requestTimeoutMs = 1200000;
    stallTimeoutMs = 180000;
    extraArgs = [
      "--cache-ram-bytes"
      "4294967296"
    ];
  };
in
{
  services.gufo.models = {
    "hy4.1-flash" = {
      artifact = "hy4.1-flash-halotq-v4";
      mmproj = "vision/mmproj-Hy4.1-flash-BF16.gguf";
      serve = large // {
        gufoPackage = packages.gufo-hy4flash;
        provider = "hy4flash";
        # The drafter alone: the server refuses `--speculative dfly`.
        dflyModel = "${
          materialized."hy4.1-flash-halotq-v4".directory
        }/drafter/Hy4.1-flash-DFly2.1.safetensors";
      };
    };
    # The uncensored adapter is catalogued but not passed: Gufo 0.44.0 takes no
    # adapter for this model. Later: extraArtifacts, --lora and
    # --lora-init-without-apply, which leaves it off until a request asks.
    "nemochonk-nano-95b" = {
      artifact = "nemochonk-nano-95b-a7b-preview-gguf";
      mmproj = "mmproj-BF16.gguf";
      mtp = "mtp-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf";
      serve = large // {
        provider = "nemochonk-nano";
      };
    };
    "embeddinggemma-2" = {
      modality = "embedding";
      artifact = "embeddinggemma-2";
      serve.provider = "embeddinggemma-2";
    };
    "qwen3-reranker-0.6b" = {
      modality = "rerank";
      artifact = "qwen3-reranker-0.6b";
      serve.provider = "qwen3-reranker";
    };
    # These two run on the NPU and answer POST /v1/systemone.
    "privacy-filter" = {
      modality = "decision";
      artifact = "privacy-filter";
      serve = {
        gufoPackage = packages.gufo-privacy-filter;
        provider = "privacy-filter";
        npu = true;
      };
    };
    "qwen3guard-stream-0.6b" = {
      modality = "decision";
      artifact = "qwen3guard-stream-0.6b";
      serve = {
        gufoPackage = packages.gufo-qwen3-guard;
        provider = "qwen3guard-stream";
        npu = true;
      };
    };
    "granite-docling-v2-2b" = {
      artifact = "granite-docling-v2-2b";
      imageInput = true;
      serve = {
        gufoPackage = packages.gufo-granite;
        provider = "granite-docling-v2-2b";
        context = 32768;
        speculative = "mtp";
      };
    };
    "granite-vision-5.0-4b" = {
      artifact = "granite-vision-5.0-4b";
      imageInput = true;
      serve = {
        gufoPackage = packages.gufo-granite;
        provider = "granite-vision-5-0-4b";
        context = 32768;
      };
    };
    # Meta's INT4 weights with their draft, as the extension measured them on
    # Gufo 0.44.0. 262144 is the extension's default context.
    "muse-glimmer-1.5-30b-int4" = {
      artifact = "muse-glimmer-1.5-30b-int4";
      dflashArtifact = "muse-glimmer-1.5-30b-int4-assistant";
      imageInput = true;
      serve = {
        gufoPackage = packages.gufo-muse-glimmer;
        provider = "muse-glimmer";
        context = 262144;
        sessions = 1;
      };
    };
    # At most 20 minutes a request, which can take longer than the recording.
    # Context and request limit are the extension's, measured on Gufo 0.45.0;
    # 0.44.0 has the same speech interface.
    "dots-scribe" = {
      modality = "asr";
      artifact = "dots.scribe-30b-bf16";
      responseHeaderSeconds = 3600;
      serve = {
        gufoPackage = packages.gufo-vibevoice-asr;
        provider = "dots-scribe";
        context = 49152;
        maxRequestBytes = 268435456;
      };
    };
  };

  # MIOpen and comgr keep what they compiled, about 0.6 GB, under $HOME. The
  # service has none, and its cache directory is on the small tmpfs root.
  services.llama-swap.settings.models =
    lib.mkIf config.services.gufo.models."granite-vision-5.0-4b".enable
      {
        "granite-vision-5.0-4b".env = [
          "MIOPEN_USER_DB_PATH=/var/lib/llama-swap/miopen/db"
          "MIOPEN_CUSTOM_CACHE_DIR=/var/lib/llama-swap/miopen/cache"
          "AMD_COMGR_CACHE_DIR=/var/lib/llama-swap/comgr"
        ];
      };
}
