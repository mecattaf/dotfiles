{
  lib,
  formats,
  runner,
  mnemon,
  profilePlugins,
}:
# A patch replaces the entire row. Keep executable session configuration in sessions.patch.yml.
let
  yaml = formats.yaml { };
  localModel = import ../../lib/local-model.nix;
  off = id: {
    inherit id;
    disabled = true;
  };
  set = id: config: { inherit id config; };
  keyedProviders = import ./cloud-providers.nix;
  inherit (import ./routes.nix { inherit localModel; }) defaultRoute routes;

  gufoModels = {
    ${localModel.modelId} = {
      name = "Hy4.1 Flash (Gufo)";
      contextWindow = 102400;
      input = [
        "text"
        "image"
      ];
      # Hy4.1 knows three: no thinking, high and max.
      reasoningEfforts = {
        off = "none";
        high = "high";
        max = "max";
      };
    };
  };
  gufo = {
    displayName = "Gufo (local)";
    api = "openai-completions";
    baseURL = "${localModel.endpoint}/v1";
    apiKeyEnv = "GUFO_API_KEY";
    compat = {
      supportsDeveloperRole = false;
      supportsReasoningEffort = true;
      supportsStore = false;
    };
    models = map (
      id:
      gufoModels.${id}
      // {
        inherit id;
        maxTokens = 16384;
      }
    ) ([ localModel.modelId ] ++ localModel.alternates);
  };
  providers = retryPolicy: keyedProviders retryPolicy // { inherit gufo; };

  # Disable session disclosure, telemetry and runtime plugin installation at the bundle level.
  policy = [
    (off "session-log-deepseek") # whole session log on every request, ON upstream
    (off "plugin-package-inventory-deepseek") # plugin inventory, ON upstream
    (off "deepseek-llm-api-extensions") # the carrier for both
    (off "llm-deepseek") # attaches both to ANY base URL, plus a user-id header
    (off "llm-deepseek-account")
    (off "deepseek-auth") # hands the key or the sign-in to DeepSeek's own routes
    (off "deepseek-account") # PKCE sign-in to the DeepSeek platform
    (off "web-search-deepseek")
    (off "web-deepseek-api")
    (off "session-telemetry-otel")
    (off "otel")
    (off "command-feedback") # /feedback; mints $DSH_HOME/.anonymous-user-id
    (off "plugin-manager")
    (off "tool-plugin-manager")
    (set "llm-pi-ai" {
      providers = providers {
        mode = "normal";
        maxRetries = 3;
      };
    })
    (set "agent-default-model" (defaultRoute // { reasoningEffort = "high"; }))
    (off "session-title-llm")
    (set "web" { fetchProvider = "http"; })
    (set "tool-web" {
      search = false;
      fetch = true;
    })
    (set "sandbox" {
      runnerCommand = [ "${runner}/bin/dsh-bwrap" ];
      runnerFailureSignatures = [
        "bwrap: "
        "dsh-bwrap: "
      ];
    })
    (set "sandbox-policy" { mode = "workspace-write"; })
    (set "approval" { policy = "ask"; })
    (set "permission" {
      presets = {
        read-only = {
          sandbox = "read-only";
          approval = "ask";
        };
        workspace-write = {
          sandbox = "workspace-write";
          approval = "ask";
        };
      };
      defaultPreset = "workspace-write";
    })
  ];

  acp = [ (set "acp" defaultRoute) ];

  # `dsh hy`: a terminal chat with the local default model.
  hy = [
    (set "agent-default-model" (routes.gufo // { reasoningEffort = "high"; }))
    (set "dsh-tui" {
      inherit (routes.gufo) provider model;
      effort = "high";
      fullscreen = true;
      # Shift+Tab. Upstream's third mode turns the sandbox and approvals off.
      modes = [
        {
          id = "default";
          plan = false;
          sandbox = "workspace-write";
          approval = "ask";
        }
        {
          id = "plan";
          plan = true;
          sandbox = "read-only";
          approval = "ask";
        }
      ];
    })
  ];

  # Only the explicit memory profile receives the write tools.
  mnemonProfile = [
    (set "agent-default-model" {
      provider = "gufo";
      model = localModel.modelId;
    })
  ]
  ++ lib.optionals (builtins.elem "mnemon" (profilePlugins.mnemon or [ ])) [
    (set "mnemon" {
      cliPath = lib.getExe mnemon;
      storageScope = "global"; # ~/.mnemon; MNEMON_DATA_DIR may select a batch store.
      lifecycleEnabled = true;
      routingGuidance = true;
      recallMode = "guided";
      writebackMode = "off";
      writeEnabled = true;
      remoteAccess = "read-only";
      tabEnabled = false;
      timeoutMs = 30000;
      embedding.enabled = false;
      idleReview.enabled = false;
      skills = {
        evolution = false;
        allowCreate = false;
        allowUpdate = false;
        autoBacktest = false;
      };
      syncEnabled = false;
      taskAgentModel = {
        mode = "fixed";
        provider = "gufo";
        model = localModel.modelId;
        followConversation = false;
      };
    })
    (set "mnemon-source-memory-spaces" {
      providers = [
        {
          use = "dsh-mnemon-provider-mnemon-native";
          instanceId = "mnemon-native";
        }
      ];
    })
    (off "mnemon-source-skills")
  ];

  smoke = [
    (set "llm-pi-ai" {
      providers = providers {
        mode = "normal";
        maxRetries = 0;
      };
    })
    (set "agent-default-model" (defaultRoute // { reasoningEffort = "low"; }))
  ];
in
{
  policy = yaml.generate "dsh-policy.patch.yml" policy;
  hy = yaml.generate "dsh-hy.patch.yml" hy;
  acp = yaml.generate "dsh-acp.patch.yml" acp;
  mnemon = yaml.generate "dsh-mnemon.patch.yml" mnemonProfile;
  smoke = yaml.generate "dsh-smoke.patch.yml" smoke;
  routeOverlays = lib.mapAttrs (
    name: route:
    let
      # `high` unless the route names its own effort; `null` drops the key.
      row = lib.filterAttrs (_: v: v != null) ({ reasoningEffort = "high"; } // route);
      effortless =
        route.provider == "gufo" && ((gufoModels.${route.model} or { }).reasoningEfforts or null) == false;
    in
    assert lib.assertMsg (!(effortless && row ? reasoningEffort))
      "dsh route ${name}: ${route.model} declares no reasoning efforts, so the route must set reasoningEffort = null";
    yaml.generate "dsh-route-${name}.patch.yml" [ (set "agent-default-model" row) ]
  ) routes;
  # Local provider data for offline config checks.
  localProviders = { inherit gufo; };
  cloudProviders = keyedProviders {
    mode = "normal";
    maxRetries = 3;
  };
  inherit defaultRoute routes;
  mnemonRows = builtins.listToAttrs (
    map (row: lib.nameValuePair row.id row.config) (lib.filter (row: row ? config) mnemonProfile)
  );
  policyIds = map (row: row.id) policy;
  disabledIds = map (row: row.id) (lib.filter (row: row.disabled or false) policy);
}
