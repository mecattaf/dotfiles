{
  pkgs,
  self,
  inputs,
}:
let
  host = self.nixosConfigurations.strix-coordinator;
  # Which models the host serves is Tom's choice (hosts/strix-coordinator/
  # models.nix), not a contract. The mechanism is checked with everything on.
  # Priority 90 beats the host's plain values and yields to mkForce below.
  on = pkgs.lib.mkOverride 90 true;
  coordinator = host.extendModules {
    modules = [
      {
        services.gufo.roster = pkgs.lib.mkForce null;
        services.gufo-nemotron-speech = {
          enable = on;
          useForCalls = on;
          microsoft.offline.enable = on;
        };
      }
    ];
  };
  # The same host with exactly this roster and nothing else selected.
  withRoster =
    roster:
    (host.extendModules {
      modules = [
        {
          services.gufo.roster = pkgs.lib.mkForce roster;
          services.gufo-nemotron-speech = {
            enable = pkgs.lib.mkForce false;
            useForCalls = pkgs.lib.mkForce false;
            microsoft.offline.enable = pkgs.lib.mkForce false;
          };
          services.local-models.artifacts = pkgs.lib.mkForce [ ];
        }
      ];
    }).config;
  none = withRoster [ ];
  one = withRoster [ "qwen3-asr-1.7b" ];
  unknown = withRoster [ "no-such-model" ];
  failed = cfg: builtins.filter (entry: !entry.assertion) cfg.assertions;
  production = coordinator.config;
  productionProxy = production.services.llama-swap.package;
  # mkGufoServe selects serve.gufoPackage when supplied, otherwise cfg.package.
  # The extension wrappers expose the unmodified host as passthru.gufo.
  fleetGufo = production.services.gufo.package;
  usesFleetGufo = package: (package.gufo or package).drvPath == fleetGufo.drvPath;
  productionModels = production.services.gufo.models;
  # Also exercise the imported module with every opt-in forced off.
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
  embPackage = c.services.gufo.models."qwen3-embedding-8b".serve.gufoPackage;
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
  speechProvider = providerOf speechPackage "nemotron-transcribe";
  speechCalls = coordinator;
  speechCallPackage = speechCalls.pkgs.call-diarize;
  speechSource = self.lib.localModelCatalog.artifacts.${speechArtifact}.source;
  speechRevision = "${speechPackage}|${speechSource.hfUrl}@${speechSource.revision}";
  microsoftOfflineId = "vibevoice-asr";
  microsoftCfg = speechCfg.microsoft;
  offlinePackage = microsoftCfg.offline.package;
  offlineProvider = providerOf offlinePackage "vibevoice-asr";
  offlineModel = speech.services.gufo.models.${microsoftOfflineId};
  offlineRoute = speech.services.llama-swap.settings.models.${microsoftOfflineId};
  # The one provider of that ID; a missing or doubled one fails the test.
  providerOf =
    package: id:
    let
      found = builtins.filter (provider: provider.id == id) package.extensionMetadata.providers;
    in
    assert builtins.length found == 1;
    builtins.head found;
  sampleCfg =
    (speechOnly.extendModules {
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
    (speechOnly.extendModules {
      modules = [ { services.gufo-nemotron-speech.microsoft.offline.useDraft = false; } ];
    }).config;
  targetOnlyModel = targetOnly.services.gufo.models.${microsoftOfflineId};
  invalidDraft =
    (speechOnly.extendModules {
      modules = [ { services.gufo-nemotron-speech.microsoft.offline.attentionMode = "eager"; } ];
    }).config;
  disabledDraft =
    (baseline.extendModules {
      modules = [ { services.gufo-nemotron-speech.microsoft.offline.attentionMode = "eager"; } ];
    }).config;
  offlineSource = self.lib.localModelCatalog.artifacts."vibevoice-asr-hf-reference".source;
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
  gallery = builtins.attrValues self.lib.modelGallery.artifacts;
  ids = [
    "Qwen-Image-2.1"
    "dots-scribe"
    "muse-glimmer-1.5-30b-int4"
    "qwen3-asr-1.7b"
    "qwen3-embedding-8b"
    "qwen3-tts-12hz-1.7b-base"
    "qwen3.8-flash-next"
  ];
in
# An empty roster loans nothing and routes nothing, and the proxy still runs.
assert none.services.local-models.artifacts == [ ];
assert none.services.llama-swap.settings.models == { };
assert none.services.llama-swap.enable && failed none == [ ];
assert builtins.elem "local-models-borrow" (map pkgs.lib.getName none.environment.systemPackages);
assert builtins.elem "local-models-prune" (map pkgs.lib.getName none.environment.systemPackages);
# One line is one route and its loan.
assert one.services.local-models.artifacts == [ "qwen3-asr-1.7b" ];
assert builtins.attrNames one.services.llama-swap.settings.models == [ "qwen3-asr-1.7b" ];
assert failed one == [ ];
# A misspelled line fails the build instead of serving nothing.
assert builtins.any (entry: pkgs.lib.hasInfix "no-such-model" entry.message) (failed unknown);
# A memory shortage kills the model before the session (#955).
assert production.systemd.services.llama-swap.serviceConfig.OOMScoreAdjust == 500;
assert proxy.enable && proxy.port == 8731;
assert fleetGufo.drvPath == inputs.gufo.packages.x86_64-linux.release.drvPath;
assert builtins.all (model: usesFleetGufo (model.serve.gufoPackage or fleetGufo)) (
  builtins.attrValues productionModels
);
# Nemotron has its own launcher. Account for it and reject untested routes.
assert usesFleetGufo production.services.gufo-nemotron-speech.package;
assert
  builtins.attrNames production.services.llama-swap.settings.models
  == builtins.attrNames (productionModels // { ${speechModel} = { }; });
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
# The voice sample is loaned once, by Gufo's speech route.
assert
  builtins.length (builtins.filter (id: id == "qwen-k2so-midway-b") c.services.local-models.artifacts)
  == 1;
assert builtins.all (id: builtins.hasAttr id models) ids;
# The one embedding route (Tom, 2026-11-10): an ordinary row on the fleet's Gufo
# with the published Qwen3-Embedding-8B extension, loaded on demand behind the
# same endpoint and swapped like every other route (no groups, asserted below),
# so it is never resident beside Flash-Next.
assert builtins.elem "qwen3-embedding-8b-q8-gguf" c.services.local-models.artifacts;
assert emb.checkEndpoint == "/ready" && emb.ttl == 600;
assert emb.useModelName == "qwen3-embedding-8b" && emb.timeouts.responseHeader == 1200;
assert !(emb ? capabilities);
assert pkgs.lib.hasSuffix "-gufo-demand-qwen3-embedding-8b \${PORT}" emb.cmd;
assert embPackage.gufo.drvPath == c.services.gufo.package.drvPath;
assert embPackage.extension == inputs.qwen3-embedding-8b-gufo-extension;
assert (providerOf embPackage "qwen3-embedding-8b").capability == "embeddings";
assert !(builtins.elem embPackage c.environment.systemPackages);
# Each extension row runs the pinned extension that offers its provider.
assert builtins.all
  (
    { id, input }:
    let
      inherit (productionModels.${id}) serve;
    in
    serve.gufoPackage.extension == inputs.${input}
    && (providerOf serve.gufoPackage serve.provider) != { }
  )
  [
    {
      id = "hy4.1-flash";
      input = "hy4-gufo-extension";
    }
    {
      id = "privacy-filter";
      input = "privacy-filter-gufo-extension";
    }
    {
      id = "qwen3guard-stream-0.6b";
      input = "qwen3-guard-gufo-extension";
    }
    {
      id = "muse-glimmer-1.5-30b-int4";
      input = "muse-glimmer-gufo-extension";
    }
    {
      id = "dots-scribe";
      input = "vibevoice-asr-gufo-extension";
    }
    {
      id = "granite-docling-v2-2b";
      input = "granite-gufo-extension";
    }
    {
      id = "granite-vision-5.0-4b";
      input = "granite-gufo-extension";
    }
  ];
# Image input comes from a projector or from the checkpoint itself.
assert builtins.all (id: builtins.elem "image" models.${id}.capabilities."in") [
  "hy4.1-flash"
  "nemochonk-nano-95b"
  "granite-vision-5.0-4b"
  "muse-glimmer-1.5-30b-int4"
];
assert builtins.all (id: !(models.${id} ? capabilities)) [
  "embeddinggemma-2"
  "privacy-filter"
  "qwen3-reranker-0.6b"
  "qwen3guard-stream-0.6b"
];
# A GGUF is passed by its file, every other checkpoint and draft by its folder.
assert pkgs.lib.hasInfix
  " --model /var/lib/local-models/qwen3-embedding-8b-q8-gguf/Qwen3-Embedding-8B-Q8_0.gguf "
  productionModels."qwen3-embedding-8b".command;
assert pkgs.lib.hasInfix " --model /var/lib/local-models/muse-glimmer-1.5-30b-int4 "
  productionModels."muse-glimmer-1.5-30b-int4".command;
assert pkgs.lib.hasInfix
  " --speculative dflash2 --dflash-model /var/lib/local-models/muse-glimmer-1.5-30b-int4-assistant"
  productionModels."muse-glimmer-1.5-30b-int4".command;
assert builtins.elem "muse-glimmer-1.5-30b-int4-assistant" c.services.local-models.artifacts;
assert pkgs.lib.hasInfix
  " asr --model /var/lib/local-models/dots.scribe-30b-bf16 --served-model-name dots-scribe --context 49152"
  productionModels."dots-scribe".command;
# The gallery names every route there is, selected or not, and a task for
# every model.
assert
  builtins.sort builtins.lessThan (builtins.filter (route: route != null) (map (a: a.route) gallery))
  == builtins.attrNames production.services.llama-swap.settings.models;
assert builtins.all (a: a.kind != "model" || a.task != null) gallery;
# The fleet runs upstream's own unmodified build.
assert c.services.gufo.package == inputs.gufo.packages.x86_64-linux.release;
# The worker has no embedding route and no loan.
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
# The Microsoft profile is an optional row in the existing deployment renderer.
# A host opts into it (Tom, 2026-12-10); it never becomes the call
# default, and a route's existence does not qualify its diarization.
assert !coordinator.options.services.gufo-nemotron-speech.microsoft.offline.enable.default;
assert builtins.attrNames microsoftCfg == [ "offline" ];
assert production.services.gufo-nemotron-speech.microsoft.offline.enable;
assert !(c.services.llama-swap.settings.models ? ${microsoftOfflineId});
assert offlineModel.serve.gufoPackage.drvPath == offlinePackage.drvPath;
assert offlineModel.serve.provider == "vibevoice-asr";
assert offlineModel.serve.context == 73728;
assert
  offlineModel.serve.vibevoiceNoiseMode == "mean" && offlineModel.serve.vibevoiceNoiseSeed == 0;
assert offlineRoute.checkEndpoint == "/ready" && offlineRoute.ttl == 120;
assert offlineRoute.timeouts.responseHeader == 3600 && !(offlineRoute ? useModelName);
assert pkgs.lib.hasSuffix "-gufo-demand-vibevoice-asr \${PORT}" offlineRoute.cmd;
assert offlineModel.serve.maxRequestBytes == 536870912;
assert pkgs.lib.hasInfix
  "asr --model /var/lib/local-models/vibevoice-asr-hf-reference --served-model-name vibevoice-asr --context 73728"
  (snapshotCommand offlineModel);
assert offlineSource.layout == "snapshot" && offlineSource.primary == "config.json";
assert offlineSource.revision == "f22241c2062b3b25272bf117397e03d73381037a";
assert builtins.length offlineSource.files == 16;
assert builtins.elem "vibevoice-asr-hf-reference" speech.services.local-models.requirements.gufo;
# The Streaming-7B provider is gone; its weights are at most a loan by hand.
assert
  !(builtins.elem "vibevoice-asr-streaming-7b-bf16" production.services.local-models.requirements.gufo);
assert microsoftCfg.offline.revision != sampleCfg.revision;
assert offlineModel.serve.vibevoiceAttentionMode == "aotriton";
assert coordinator.options.services.gufo-nemotron-speech.microsoft.offline.useDraft.default;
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
assert targetOnlyModel.extraArtifacts == [ ] && !(targetOnlyModel.serve ? vibevoiceDraft);
assert !(builtins.elem draftArtifact targetOnly.services.local-models.requirements.gufo);
assert !(builtins.elem draftArtifact targetOnly.services.local-models.artifacts);
assert builtins.elem draftArtifact speech.services.local-models.requirements.gufo;
assert
  builtins.length (builtins.filter (id: id == draftArtifact) speech.services.local-models.artifacts)
  == 1;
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
assert
  microsoftCfg.offline.revision
  != targetOnly.services.gufo-nemotron-speech.microsoft.offline.revision;
assert pkgs.lib.hasInfix "--vibevoice-attention-mode aotriton" (snapshotCommand offlineModel);
assert pkgs.lib.hasInfix "--vibevoice-noise-mode mean" (snapshotCommand offlineModel);
assert pkgs.lib.hasInfix "|attention=eager:native-hip" sampleCfg.revision;
assert pkgs.lib.hasInfix "|noise=mean:seed=0" microsoftCfg.offline.revision;
assert pkgs.lib.hasInfix "|noise=sample:seed=0" sampleCfg.revision;
assert pkgs.lib.hasInfix "|attention=aotriton:native-hip" microsoftCfg.offline.revision;
assert pkgs.lib.hasPrefix "${offlinePackage}|${offlineSource.hfUrl}@${offlineSource.revision}"
  microsoftCfg.offline.revision;
assert builtins.all (entry: entry.assertion) speech.assertions;
# Both imported options still default off; a host opts in explicitly.
assert !coordinator.options.services.gufo-nemotron-speech.enable.default;
assert !coordinator.options.services.gufo-nemotron-speech.useForCalls.default;
assert production.services.gufo-nemotron-speech.enable;
assert production.services.gufo-nemotron-speech.useForCalls;
# Since v280 the proxy releases multipart files while restoring the buffered
# request body. Exercise the deployed proxy in the lifecycle tests below.
assert productionProxy.version == "286";
assert productionProxy.drvPath == proxy.package.drvPath;
assert speech.services.llama-swap.package.drvPath == productionProxy.drvPath;
assert worker.services.llama-swap.package.drvPath == productionProxy.drvPath;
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
# Disabling both opt-ins removes the route and loan, and does not bring back
# the Python reference with its ROCm and PyTorch closure.
assert !baseline.pkgs.call-diarize.includePythonReference;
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
# Both routes run upstream's unmodified build with one published extension
# each, loaded as a module. Gufo builds the module and the package build fails
# unless the binary then loads it (pkgs/gufo-with-extension.nix); the
# extensions' own CPU tests run in their repositories.
assert builtins.all (package: package.gufo.drvPath == c.services.gufo.package.drvPath) [
  speechPackage
  offlinePackage
];
assert speechPackage.extension == inputs.call-diarization-gufo-extension;
assert offlinePackage.extension == inputs.vibevoice-asr-gufo-extension;
assert speechPackage.modules.CMAKE_PREFIX_PATH == "${speechPackage.nemo-speech-cpp}";
assert offlinePackage.modules.PKG_CONFIG_LIBDIR == "${offlinePackage.aotriton}/lib/pkgconfig";
assert speechProvider.capability == "speech_recognition";
assert speechProvider.model_ids == [ speechModel ] && !speechProvider.serving.hip;
assert offlineProvider.capability == "speech_recognition";
assert offlineProvider.model_ids == [ microsoftOfflineId ] && offlineProvider.serving.hip;
assert !speechCallPackage.includePythonReference;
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
