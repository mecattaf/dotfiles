{
  lib,
  pkgs,
  cfg,
  textUnits,
  unitOf,
  waitReady,
  artifactsOf,
}:
let
  catalog = import ../lib/local-models.nix { inherit lib; };
  modelStore = import ../lib/model-store.nix { inherit catalog lib; };

  dirOf = id: modelStore.materialized.${id}.directory;
  primaryOf = id: modelStore.materialized.${id}.primary;

  # Every file of the named artifacts present at its catalog size, or a clear
  # refusal naming the explicit borrow command.
  bundleCheckFor = import ../lib/model-bundle-check.nix { inherit lib pkgs modelStore; };
  speculativeArgs =
    m:
    if m.mtp != null then
      [
        "--speculative"
        "mtp"
        "--mtp-model"
        "${dirOf m.artifact}/${m.mtp}"
      ]
    else if m.dflashArtifact != null then
      [
        "--speculative"
        "dflash2"
        "--dflash-model"
        (primaryOf m.dflashArtifact)
      ]
    else if m.dsparkArtifact != null then
      [
        "--speculative"
        "dspark"
        "--dspark-model"
        (primaryOf m.dsparkArtifact)
      ]
    else
      [ ];

  llmArgs =
    m:
    [
      "serve"
      "llm"
      "--host"
      cfg.host
      "--port"
      (toString cfg.port)
      "--model"
      (primaryOf m.artifact)
      "--served-model-name"
      m.servedModelName
      "--sessions"
      (toString m.sessions)
      "--context"
      (toString m.context)
    ]
    ++ lib.optionals (m.mmproj != null) [
      "--mmproj"
      "${dirOf m.artifact}/${m.mmproj}"
    ]
    ++ speculativeArgs m
    ++ m.extraArgs;

  # The GPU, nothing else: a dynamic user in the render and video groups,
  # read-only weights, no home, no writable system paths.
  gpuServiceConfig = {
    DynamicUser = true;
    SupplementaryGroups = [
      "render"
      "video"
    ];
    LimitMEMLOCK = "infinity";
    ProtectSystem = "strict";
    ProtectHome = true;
    PrivateTmp = true;
    NoNewPrivileges = true;
    # "-": a host that never borrowed has no model root, and starts anyway.
    ReadOnlyPaths = [ "-${modelStore.runtimeRoot}" ];
    # The kernel ranks a process by the memory it sees, and GPU memory is not
    # part of that: a loaded model shows about 0.5 GiB. On 2026-12-19 it killed
    # tom's session (oom_score_adj 100 to 200) and left the model (#955). The
    # model goes first instead; llama-swap loads it again on the next request.
    # For the same reason no memory cgroup limit is set here: none would act.
    OOMScoreAdjust = 500;
    # A cold load of a 100 GiB model from NVMe takes minutes.
    TimeoutStartSec = "45min";
    TimeoutStopSec = "2min";
    Restart = "on-failure";
    RestartSec = "30s";
  };

  mkLlmUnit = name: m: {
    description = "Gufo text model ${m.servedModelName} (${m.artifact})";
    conflicts = (lib.remove (unitOf name) textUnits) ++ [
      "gufo-image.service"
      "llama-swap.service"
    ];
    wantedBy = [ ];
    serviceConfig = gpuServiceConfig // {
      MemorySwapMax = 0;
      ExecStartPre = "${bundleCheckFor (artifactsOf m)}";
      ExecStart = lib.escapeShellArgs ([ (lib.getExe' cfg.package "gufo") ] ++ llmArgs m);
      ExecStartPost = "${waitReady cfg.port "/ready"}";
    };
  };

  mkAuxUnit =
    {
      modality,
      artifact,
      port,
      args ? [ ],
      extraArtifacts ? [ ],
      conflicts ? [ ],
    }:
    {
      description = "Gufo ${modality} (${artifact}), on demand";
      conflicts = conflicts ++ [ "llama-swap.service" ];
      serviceConfig = gpuServiceConfig // {
        ExecStartPre = "${bundleCheckFor ([ artifact ] ++ extraArtifacts)}";
        ExecStart = lib.escapeShellArgs (
          [
            (lib.getExe' cfg.package "gufo")
            "serve"
            modality
            "--host"
            "127.0.0.1"
            "--port"
            (toString port)
            "--model"
            (dirOf artifact)
          ]
          ++ args
        );
        ExecStartPost = "${waitReady port "/ready"}";
      };
    };

in
{
  llama-swap = {
    wantedBy = lib.mkForce (lib.optional cfg.autoStart "multi-user.target");
    conflicts = textUnits ++ [
      "gufo-image.service"
      "gufo-tts.service"
      "gufo-asr.service"
    ];
    serviceConfig = (builtins.removeAttrs gpuServiceConfig [ "RestartSec" ]) // {
      MemorySwapMax = 0;
      # Preserve JIT support until all routes have passed a cold GPU load with W^X enabled.
      MemoryDenyWriteExecute = lib.mkForce false;
      # The activity store (store.path in gufo.nix).
      StateDirectory = "llama-swap";
      StateDirectoryMode = "0750";
    };
  };
  gufo-llm = mkLlmUnit "flash" cfg.llm;

  gufo-tts = mkAuxUnit {
    modality = "tts";
    inherit (cfg.tts) artifact port;
    extraArtifacts = lib.unique (lib.mapAttrsToList (_: v: v.artifact) cfg.tts.voices);
    args = lib.concatLists (
      lib.mapAttrsToList (name: v: [
        "--voice"
        "${name}=${dirOf v.artifact}/${v.wav}"
        "--voice-text"
        "${name}=${dirOf v.artifact}/${v.text}"
      ]) cfg.tts.voices
    );
  };

  # Per job only: speech input stays out (Tom, 2026-09-30), so nothing
  # starts this at boot or keeps it running.
  gufo-asr = mkAuxUnit {
    modality = "asr";
    inherit (cfg.asr) artifact port;
  };

  # 31 GiB of BF16 weights do not fit beside Flash-Next, so it takes the
  # GPU from every text unit while it runs.
  gufo-image = mkAuxUnit {
    modality = "image";
    inherit (cfg.image) artifact port;
    args = [
      "--served-model-name"
      "Qwen-Image-2.1"
    ];
    conflicts = textUnits;
  };
}
// lib.mapAttrs' (name: m: lib.nameValuePair "gufo-llm-${name}" (mkLlmUnit name m)) cfg.alternates
