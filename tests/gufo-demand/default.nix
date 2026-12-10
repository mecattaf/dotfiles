{
  pkgs,
  self,
  inputs,
}:
let
  coordinator = self.nixosConfigurations.strix-coordinator;
  production = coordinator.config;
  productionProxy = production.services.llama-swap.package;
  # The host opts in explicitly. Also exercise the imported module with every
  # opt-in forced off, independently of that production choice.
  baseline = coordinator.extendModules {
    modules = [
      {
        services.gufo-nemotron-speech = {
          enable = pkgs.lib.mkForce false;
          useForCalls = pkgs.lib.mkForce false;
          microsoft.offline.enable = pkgs.lib.mkForce false;
        };
      }
    ];
  };
  c = baseline.config;
  worker = self.nixosConfigurations.strix-worker.config;
  emb = models."qwen3-embedding-8b";
  embCfg = c.services.gufo-embedding;
  proxy = c.services.llama-swap;
  models = proxy.settings.models;
  extended =
    (baseline.extendModules {
      modules = [
        {
          services.gufo.models."flash-short" = {
            artifact = "qwen38-flash-next-gguf";
            serve = {
              context = 32768;
              sessions = 1;
              think = "off";
            };
            idleSeconds = 180;
          };
        }
      ];
    }).config;
  extra = extended.services.llama-swap.settings.models."flash-short";
  speechArtifact = "nemotron-3.5-transcribe-iq4-nl-reference";
  speechModel = "nemotron-3.5-transcribe";
  speechOnly = coordinator.extendModules {
    modules = [
      { services.gufo-nemotron-speech.useForCalls = pkgs.lib.mkForce false; }
    ];
  };
  speech = speechOnly.config;
  speechCfg = speech.services.gufo-nemotron-speech;
  speechRoute = speech.services.llama-swap.settings.models.${speechModel};
  speechPackage = speechCfg.package;
  speechProviders = builtins.filter (
    provider: provider.id == "nemotron-transcribe"
  ) speechPackage.extensionMetadata.providers;
  speechProvider = builtins.head speechProviders;
  speechCalls = coordinator;
  speechCallPackage = speechCalls.pkgs.call-diarize;
  speechSource = self.lib.localModelCatalog.artifacts.${speechArtifact}.source;
  speechRevision = "${speechPackage}|${speechSource.hfUrl}@${speechSource.revision}";
  microsoftOfflineId = "vibevoice-asr";
  microsoftStreamingId = "vibevoice-asr-streaming-7b";
  microsoftRoutes = speechOnly.extendModules {
    modules = [
      {
        services.gufo-nemotron-speech.microsoft = {
          offline.enable = true;
          streaming.enable = true;
        };
      }
    ];
  };
  microsoft = microsoftRoutes.config;
  microsoftCalls = coordinator.extendModules {
    modules = [
      {
        services.gufo-nemotron-speech.microsoft = {
          offline.enable = true;
          streaming.enable = true;
        };
      }
    ];
  };
  microsoftCallPackage = microsoftCalls.pkgs.call-diarize;
  microsoftCfg = microsoft.services.gufo-nemotron-speech.microsoft;
  offlineModel = microsoft.services.gufo.models.${microsoftOfflineId};
  streamingModel = microsoft.services.gufo.models.${microsoftStreamingId};
  offlineRoute = microsoft.services.llama-swap.settings.models.${microsoftOfflineId};
  streamingRoute = microsoft.services.llama-swap.settings.models.${microsoftStreamingId};
  sampleCfg =
    (microsoftRoutes.extendModules {
      modules = [
        {
          services.gufo-nemotron-speech.microsoft.offline = {
            noiseMode = "sample";
            attentionMode = "eager";
            useDraft = false;
          };
        }
      ];
    }).config.services.gufo-nemotron-speech.microsoft.offline;
  draftArtifact = "vibevoice-asr-dflash2-bf16-reference";
  draftSource = self.lib.localModelCatalog.artifacts.${draftArtifact}.source;
  targetOnly =
    (microsoftRoutes.extendModules {
      modules = [ { services.gufo-nemotron-speech.microsoft.offline.useDraft = false; } ];
    }).config;
  targetOnlyModel = targetOnly.services.gufo.models.${microsoftOfflineId};
  invalidDraft =
    (microsoftRoutes.extendModules {
      modules = [ { services.gufo-nemotron-speech.microsoft.offline.attentionMode = "eager"; } ];
    }).config;
  disabledDraft =
    (baseline.extendModules {
      modules = [ { services.gufo-nemotron-speech.microsoft.offline.attentionMode = "eager"; } ];
    }).config;
  offlineSource = self.lib.localModelCatalog.artifacts."vibevoice-asr-hf-reference".source;
  streamingSource = self.lib.localModelCatalog.artifacts."vibevoice-asr-streaming-7b-bf16".source;
  snapshotCommand =
    model:
    inputs.gufo.lib.x86_64-linux.mkGufoServe (
      model.serve
      // {
        inherit (model) modality servedModelName;
        model = "/var/lib/local-models/${model.artifact}";
        host = "127.0.0.1";
        port = "$GUFO_DEMAND_PORT";
      }
    );
  microsoftModelRevisions = {
    ${speechModel} = speechRevision;
    ${microsoftOfflineId} = microsoftCfg.offline.revision;
    ${microsoftStreamingId} = microsoftCfg.streaming.revision;
  };
  ids = [
    "Qwen-Image-2.1"
    "qwen3-asr-1.7b"
    "qwen3-embedding-8b"
    "qwen3-tts-12hz-1.7b-base"
    "qwen3.8-flash-next"
  ];
in
assert proxy.enable && proxy.port == 8731;
# Models outside Tom's 2026-11-25 keep set have no route and no loan: no 27B
# alternate or ARA route, no abliterated SuperROC route, no Hy-Memory route.
assert builtins.all (id: !(models ? ${id})) [
  "qwen3.8-27b"
  "qwen3.8-27b-ara"
  "qwen3.8-27b-q8"
  "qwen3.8-flash-next-abliterated"
  "hy-memory-30b-a3b"
];
assert builtins.all (id: !(builtins.elem id c.services.local-models.artifacts)) [
  "qwen38-27b-gguf"
  "qwen38-27b-q8-gguf"
  "qwen38-27b-dflash2-gguf"
  "qwen38-27b-heretic-ara-q8-gguf"
  "qwen38-flash-next-abliterated-rocmfp4-gguf"
  "hy-memory-30b-a3b-q8-gguf"
];
assert c.services.gufo.alternates == { };
# Gufo and the production qwentts.cpp voice share one loan, not duplicate IDs.
assert
  builtins.length (builtins.filter (id: id == "qwen-k2so-midway-b") c.services.local-models.artifacts)
  == 1;
assert builtins.all (id: builtins.hasAttr id models) ids;
# The one embedding route (Tom, 2026-11-10): Gufo v0.33.0 with the vendored
# Qwen3-Embedding-8B extension compiled in, loaded on demand behind the same
# endpoint and swapped like every other route (no groups, asserted below), so
# it is never resident beside Flash-Next.
assert embCfg.enable;
assert builtins.elem "qwen3-embedding-8b-q8-gguf" c.services.local-models.artifacts;
assert emb.checkEndpoint == "/ready" && emb.ttl == 600;
assert emb.useModelName == "qwen3-embedding-8b";
assert !(emb ? capabilities);
assert pkgs.lib.hasSuffix "-gufo-demand-embedding-qwen3-embedding-8b \${PORT}" emb.cmd;
assert pkgs.lib.hasPrefix "${embCfg.package}/bin/gufo serve " embCfg.command;
assert pkgs.lib.hasInfix
  " serve --host 127.0.0.1 --port $GUFO_DEMAND_PORT embedding --model /var/lib/local-models/qwen3-embedding-8b-q8-gguf/Qwen3-Embedding-8B-Q8_0.gguf --served-model-name qwen3-embedding-8b"
  embCfg.command;
assert !(pkgs.lib.hasInfix " -hf" embCfg.command);
# The extension's provider is compiled in: only that form carries the
# metadata mkGufoServe validates the embedding modality against.
assert builtins.elem "qwen3-embedding" (map (p: p.id) embCfg.package.extensionMetadata.providers);
# Engine isolation: the fleet uses the official release; the embedding engine is
# reached only through its launcher.
assert c.services.gufo.package == inputs.gufo.packages.x86_64-linux.release;
assert embCfg.package != c.services.gufo.package;
assert !(builtins.elem embCfg.package c.environment.systemPackages);
# The worker has no embedding route and no loan.
assert !worker.services.gufo-embedding.enable;
assert !(worker.services.llama-swap.settings.models ? "qwen3-embedding-8b");
assert !(builtins.elem "qwen3-embedding-8b-q8-gguf" worker.services.local-models.artifacts);
assert !(proxy.settings ? hooks) && !(proxy.settings ? groups);
assert models."qwen3.8-flash-next".ttl == 600;
assert models."qwen3-tts-12hz-1.7b-base".ttl == 120;
assert models."qwen3-asr-1.7b".ttl == 120;
assert models."qwen3.8-flash-next".capabilities.context == 102400;
assert builtins.all (id: models.${id}.checkEndpoint == "/ready" && models.${id}.ttl > 0) ids;
assert c.systemd.services.gufo-llm.wantedBy == [ ];
assert c.systemd.services.llama-swap.wantedBy == [ "multi-user.target" ];
assert !(c.systemd.services ? gufo-tp2);
assert !(c.systemd.services ? ds4);
assert !(builtins.elem proxy.port c.networking.firewall.allowedTCPPorts);
assert builtins.all (id: builtins.hasAttr id extended.services.llama-swap.settings.models) ids;
assert extra.ttl == 180 && extra.capabilities.context == 32768;
assert extra.useModelName == "flash-short";
assert builtins.elem "qwen38-flash-next-gguf" extended.services.local-models.artifacts;
# Microsoft profiles are optional rows in the existing deployment renderer.
# Neither route existence nor short streaming tests qualify offline diarization.
assert !coordinator.options.services.gufo-nemotron-speech.microsoft.offline.enable.default;
assert !coordinator.options.services.gufo-nemotron-speech.microsoft.streaming.enable.default;
# The coordinator opts into offline Microsoft only (Tom, 2026-12-10); Streaming
# failed four-speaker diarization and stays off.
assert production.services.gufo-nemotron-speech.microsoft.offline.enable;
assert !production.services.gufo-nemotron-speech.microsoft.streaming.enable;
assert production.services.llama-swap.settings.models ? ${microsoftOfflineId};
assert !(production.services.llama-swap.settings.models ? ${microsoftStreamingId});
assert !(c.services.llama-swap.settings.models ? ${microsoftOfflineId});
assert microsoftRoutes.pkgs.call-diarize.drvPath == speechOnly.pkgs.call-diarize.drvPath;
assert microsoftCallPackage.drvPath != speechCallPackage.drvPath;
assert !microsoftCallPackage.includePythonReference;
assert pkgs.lib.hasInfix
  (builtins.unsafeDiscardStringContext "--set-default CALL_DIARIZE_ASR_MODEL_REVISIONS ${pkgs.lib.escapeShellArg (builtins.toJSON microsoftModelRevisions)}")
  microsoftCallPackage.installPhase;
assert microsoft.services.gufo.package.drvPath == speech.services.gufo.package.drvPath;
assert microsoft.services.llama-swap.settings.models.${speechModel} == speechRoute;
assert
  builtins.removeAttrs microsoft.services.llama-swap.settings.models [
    microsoftStreamingId
  ] == speech.services.llama-swap.settings.models;
assert
  !(microsoft.services.llama-swap.settings ? groups)
  && !(microsoft.services.llama-swap.settings ? hooks);
assert microsoft.services.llama-swap.package.drvPath == speech.services.llama-swap.package.drvPath;
assert offlineModel.serve.gufoPackage.drvPath == speechPackage.drvPath;
assert streamingModel.serve.gufoPackage.drvPath == speechPackage.drvPath;
assert offlineModel.serve.provider == "vibevoice-asr";
assert streamingModel.serve.provider == "vibevoice-asr-streaming";
assert offlineModel.serve.context == 73728 && streamingModel.serve.context == 65536;
assert
  offlineModel.serve.vibevoiceNoiseMode == "mean" && offlineModel.serve.vibevoiceNoiseSeed == 0;
assert
  streamingModel.serve.vibevoiceNoiseSeed == 42
  && !(streamingModel.serve ? vibevoiceNoiseMode)
  && streamingModel.serve.vibevoiceAttentionMode == "eager";
assert builtins.all
  (
    route:
    route.checkEndpoint == "/ready"
    && route.ttl == 120
    && route.timeouts.responseHeader == 3600
    && !(route ? useModelName)
  )
  [
    offlineRoute
    streamingRoute
  ];
assert builtins.all (model: model.serve.maxRequestBytes == 536870912) [
  offlineModel
  streamingModel
];
assert pkgs.lib.hasInfix
  "asr --model /var/lib/local-models/vibevoice-asr-hf-reference --served-model-name vibevoice-asr --context 73728"
  (snapshotCommand offlineModel);
assert pkgs.lib.hasInfix
  "asr --model /var/lib/local-models/vibevoice-asr-streaming-7b-bf16 --served-model-name vibevoice-asr-streaming-7b --context 65536"
  (snapshotCommand streamingModel);
assert offlineSource.layout == "snapshot" && offlineSource.primary == "config.json";
assert offlineSource.revision == "f22241c2062b3b25272bf117397e03d73381037a";
assert
  streamingSource.layout == "snapshot"
  && streamingSource.revision == "60d858b518b4e19d404af3737f848fc185b30177";
assert builtins.length offlineSource.files == 16;
assert builtins.elem "vibevoice-asr-hf-reference" microsoft.services.local-models.requirements.gufo;
assert builtins.elem "vibevoice-asr-streaming-7b-bf16"
  microsoft.services.local-models.requirements.gufo;
assert
  builtins.length (
    builtins.filter (
      id: id == "vibevoice-asr-streaming-7b-bf16"
    ) microsoft.services.local-models.artifacts
  ) == 1;
assert microsoftCfg.offline.revision != sampleCfg.revision;
assert offlineModel.serve.vibevoiceAttentionMode == "aotriton";
assert coordinator.options.services.gufo-nemotron-speech.microsoft.offline.useDraft.default;
assert !(coordinator.options.services.gufo-nemotron-speech.microsoft.streaming ? useDraft);
assert !(builtins.elem draftArtifact c.services.local-models.artifacts);
assert !(builtins.elem "vibevoice-asr-hf-reference" c.services.local-models.artifacts);
assert builtins.all
  (id: builtins.length (builtins.filter (x: x == id) production.services.local-models.artifacts) == 1)
  [
    draftArtifact
    "vibevoice-asr-hf-reference"
  ];
assert production.services.llama-swap.settings.models.${microsoftOfflineId} == offlineRoute;
assert offlineModel.extraArtifacts == [ draftArtifact ];
assert
  offlineModel.serve.vibevoiceDraft == "/var/lib/local-models/${draftArtifact}/model.safetensors";
assert pkgs.lib.hasInfix
  "--vibevoice-draft /var/lib/local-models/${draftArtifact}/model.safetensors"
  (snapshotCommand offlineModel);
assert !(streamingModel.serve ? vibevoiceDraft) && streamingModel.extraArtifacts == [ ];
assert targetOnlyModel.extraArtifacts == [ ] && !(targetOnlyModel.serve ? vibevoiceDraft);
assert !(builtins.elem draftArtifact targetOnly.services.local-models.requirements.gufo);
assert !(builtins.elem draftArtifact targetOnly.services.local-models.artifacts);
assert builtins.elem draftArtifact microsoft.services.local-models.requirements.gufo;
assert
  builtins.length (
    builtins.filter (id: id == draftArtifact) microsoft.services.local-models.artifacts
  ) == 1;
assert builtins.any (
  entry: !entry.assertion && pkgs.lib.hasInfix "DFlash2 requires" entry.message
) invalidDraft.assertions;
assert builtins.all (entry: entry.assertion) disabledDraft.assertions;
assert draftSource.layout == "snapshot" && draftSource.primary == "model.safetensors";
assert draftSource.hfUrl == "https://huggingface.co/Ar4ikov/VibeVoice-ASR-DFlash2-Drafter";
assert
  draftSource.revision == "795e2a5df698ecf54b99bd629aca50758d062be9"
  && builtins.length draftSource.files == 3;
assert pkgs.lib.hasInfix "|draft=${draftSource.hfUrl}@${draftSource.revision}"
  microsoftCfg.offline.revision;
assert pkgs.lib.hasInfix "|draft=none"
  targetOnly.services.gufo-nemotron-speech.microsoft.offline.revision;
assert pkgs.lib.hasInfix "|draft=none" microsoftCfg.streaming.revision;
assert
  microsoftCfg.offline.revision
  != targetOnly.services.gufo-nemotron-speech.microsoft.offline.revision;
assert pkgs.lib.hasInfix "--vibevoice-attention-mode aotriton" (snapshotCommand offlineModel);
assert pkgs.lib.hasInfix "--vibevoice-noise-mode mean" (snapshotCommand offlineModel);
assert pkgs.lib.hasInfix "|attention=eager:native-hip" sampleCfg.revision;
assert pkgs.lib.hasInfix "|attention=eager:native-hip" microsoftCfg.streaming.revision;
assert pkgs.lib.hasInfix "|noise=mean:seed=0" microsoftCfg.offline.revision;
assert pkgs.lib.hasInfix "|noise=sample:seed=0" sampleCfg.revision;
assert pkgs.lib.hasInfix "|attention=aotriton:native-hip" microsoftCfg.offline.revision;
assert pkgs.lib.hasPrefix "${speechPackage}|${offlineSource.hfUrl}@${offlineSource.revision}"
  microsoftCfg.offline.revision;
assert builtins.all (entry: entry.assertion) microsoft.assertions;
# Both imported options still default off; the coordinator opts in explicitly.
assert !coordinator.options.services.gufo-nemotron-speech.enable.default;
assert !coordinator.options.services.gufo-nemotron-speech.useForCalls.default;
assert production.services.gufo-nemotron-speech.enable;
assert production.services.gufo-nemotron-speech.useForCalls;
assert productionProxy.version == "240";
assert productionProxy.src == proxy.package.src;
assert builtins.elem ../../pkgs/llama-swap-multipart.patch productionProxy.patches;
assert !(builtins.elem ../../pkgs/llama-swap-multipart.patch (proxy.package.patches or [ ]));
assert speech.services.llama-swap.package.drvPath == productionProxy.drvPath;
assert
  !(builtins.elem ../../pkgs/llama-swap-multipart.patch (
    worker.services.llama-swap.package.patches or [ ]
  ));
assert production.services.llama-swap.settings.models.${speechModel} == speechRoute;
assert
  builtins.attrNames production.services.llama-swap.settings.models == builtins.sort builtins.lessThan
    (
      builtins.attrNames models
      ++ [
        speechModel
        microsoftOfflineId
      ]
    );
assert !(production.services.llama-swap.settings ? hooks);
assert !(production.services.llama-swap.settings ? groups);
# Disabling both opt-ins removes the route and loan and retains legacy calls.
assert !c.services.gufo-nemotron-speech.enable;
assert !c.services.gufo-nemotron-speech.useForCalls;
assert !(models ? ${speechModel});
assert !(c.services.local-models.requirements ? gufo-nemotron-speech);
assert !(builtins.elem speechArtifact c.services.local-models.artifacts);
assert !worker.services.gufo-nemotron-speech.enable;
assert !worker.services.gufo-nemotron-speech.useForCalls;
assert !(worker.services.llama-swap.settings.models ? ${speechModel});
assert !(builtins.elem speechArtifact worker.services.local-models.artifacts);
assert speech.services.gufo.package.drvPath == c.services.gufo.package.drvPath;
assert speechOnly.pkgs.call-diarize.drvPath == baseline.pkgs.call-diarize.drvPath;
assert
  builtins.removeAttrs speech.services.llama-swap.settings.models [
    speechModel
    microsoftOfflineId
  ] == models;
assert !(builtins.elem speechPackage speech.environment.systemPackages);
assert speech.services.local-models.requirements.gufo-nemotron-speech == [ speechArtifact ];
assert
  builtins.length (builtins.filter (id: id == speechArtifact) speech.services.local-models.artifacts)
  == 1;
assert speechRoute.checkEndpoint == "/ready" && speechRoute.ttl == 120;
assert speechRoute.timeouts.responseHeader == 3600;
assert !(speechRoute ? useModelName) && !(speechRoute ? capabilities);
assert pkgs.lib.hasSuffix "-gufo-demand-nemotron-speech \${PORT}" speechRoute.cmd;
assert pkgs.lib.hasPrefix "${speechPackage}/bin/gufo serve " speechCfg.command;
assert pkgs.lib.hasInfix
  "--host 127.0.0.1 --max-request-bytes 536870912 --port $GUFO_DEMAND_PORT asr --model /var/lib/local-models/${speechArtifact}/${speechSource.primary} --served-model-name ${speechModel} --context 73728"
  speechCfg.command;
# This is a tested native Vulkan SDK provider. Null XRT/IRON dependencies alone
# are insufficient: the patched CMake NPU switch must also be explicitly off.
assert speechPackage.checked && speechPackage.doCheck;
assert speechPackage.xrt == null && speechPackage.iron == null;
assert builtins.elem "-DGUFO_EXTENSIONS=call_diarization" speechPackage.cmakeFlags;
assert builtins.elem "-DENGINE_ENABLE_HIP=ON" speechPackage.cmakeFlags;
assert builtins.elem "-DENGINE_ENABLE_NPU=OFF" speechPackage.cmakeFlags;
assert builtins.elem "-DBUILD_TESTING=ON" speechPackage.cmakeFlags;
assert builtins.elem ../../tools/diarization-bench/gufo-no-npu.patch speechPackage.patches;
assert speechPackage.speechBackend == "vulkan";
assert speechPackage.nativeSpeechSdk.backend == "vulkan";
assert speechPackage.nativeSpeechSdk.drvPath == self.packages.x86_64-linux.nemo-speech-cpp.drvPath;
assert speechPackage.extensionMetadata.selectionMode == "explicit";
assert speechPackage.extensionMetadata.extensions == [ "call_diarization" ];
assert
  map (provider: provider.id) speechPackage.extensionMetadata.providers == [
    "nemotron-transcribe"
    "vibevoice-asr"
    "vibevoice-asr-streaming"
  ];
# Native install profiles describe source availability; route enablement and
# runtime quality qualification remain separate.
assert !speechCallPackage.includePythonReference;
assert
  speechPackage.extensionMetadata.models == [
    {
      id = "nemotron-3.5-transcribe";
      extension = "call_diarization";
    }
    {
      id = "vibevoice-asr";
      extension = "call_diarization";
    }
    {
      id = "vibevoice-asr-streaming-7b";
      extension = "call_diarization";
    }
  ];
assert
  map (option: option.name) speechPackage.extensionMetadata.options == [
    "--vibevoice-noise-seed"
    "--nemotron-speaker-segments"
    "--vibevoice-noise-mode"
    "--vibevoice-attention-mode"
    "--vibevoice-draft"
  ];
assert speechPackage.doInstallCheck;
assert pkgs.lib.hasInfix ''grep -Fx "Extension selection: explicit"''
  speechPackage.installCheckPhase;
assert !(pkgs.lib.hasInfix "Extension selection: discovery" speechPackage.installCheckPhase);
assert pkgs.lib.hasInfix "$out/bin/gufo diagnose --section extensions --json"
  speechPackage.installCheckPhase;
assert pkgs.lib.hasInfix "$out/bin/gufo-server --help" speechPackage.installCheckPhase;
assert pkgs.lib.hasInfix "$out/share/licenses/gufo/LICENSE" speechPackage.installCheckPhase;
assert pkgs.lib.hasInfix "$out/share/licenses/gufo/third-party/DS4-GB10.txt"
  speechPackage.installCheckPhase;
assert !(pkgs.lib.hasInfix "third-party/LICENSE.ds4" speechPackage.installCheckPhase);
assert builtins.length speechProviders == 1;
assert speechProvider.capability == "speech_recognition";
assert speechProvider.model_ids == [ speechModel ] && !speechProvider.serving.hip;
# The calls opt-in must take effect after the normal call-diarize overlay. Check
# the resulting wrapper configuration, so a hidden/overwritten overlay fails.
assert speechCallPackage.drvPath != baseline.pkgs.call-diarize.drvPath;
assert pkgs.lib.hasInfix "--set-default CALL_DIARIZE_ASR_BACKEND gufo"
  speechCallPackage.installPhase;
assert pkgs.lib.hasInfix "--set-default CALL_DIARIZE_ASR_URL http://127.0.0.1:8731"
  speechCallPackage.installPhase;
assert pkgs.lib.hasInfix
  (builtins.unsafeDiscardStringContext "--set-default CALL_DIARIZE_ASR_REVISION ${pkgs.lib.escapeShellArg speechRevision}")
  speechCallPackage.installPhase;
assert pkgs.lib.hasInfix
  (builtins.unsafeDiscardStringContext "--set-default CALL_DIARIZE_ASR_MODEL_REVISIONS ${
    pkgs.lib.escapeShellArg (
      builtins.toJSON {
        ${speechModel} = speechRevision;
        ${microsoftOfflineId} = production.services.gufo-nemotron-speech.microsoft.offline.revision;
      }
    )
  }")
  speechCallPackage.installPhase;
assert pkgs.lib.hasInfix "--set-default CALL_DIARIZE_GUFO_PUBLISH true"
  speechCallPackage.installPhase;
assert builtins.all (entry: entry.assertion) speechCalls.config.assertions;
pkgs.runCommand "gufo-demand"
  {
    nativeBuildInputs = [
      (pkgs.python3.withPackages (p: [ p.pillow ]))
      productionProxy
    ];
  }
  ''
    export PYTHONDONTWRITEBYTECODE=1
    export LLAMA_SWAP=${productionProxy}/bin/llama-swap
    python3 ${./test_lifecycle.py} -v
    export PYTHONPATH=${../../lib/python}:${../../pkgs/handwriting-intake}
    export LOCAL_MODEL_ENDPOINT=http://127.0.0.1:1
    python3 -m unittest discover -s ${../../pkgs/handwriting-intake} -p test_intake.py -v
    touch "$out"
  ''
