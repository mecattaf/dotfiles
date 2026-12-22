{
  lib,
  writeShellApplication,
  formats,
  bubblewrap,
  coreutils,
  findutils,
  writeText,
  llm-agents,
  dsh-plugins,
  mnemon,
  # As with nvim's plugin table: Nix delivers packages; this explicit list
  # selects what each hand-run profile loads. No runtime installer.
  profilePlugins ? {
    mnemon = [
      "stderr-log"
      "mnemon"
    ];
    zen = [
      "stderr-log"
      "opencode-zen-free"
    ];
    native = [
      "stderr-log"
      "kitty-native"
    ];
  },
  # The same slot selects one file per provider. The default wrapper reads no credentials.
  keyFiles ? { },
  # The stock profiles the wrapper will boot. Everything else, but the
  # Nix-declared profiles below, is refused, so a custom profile cannot carry
  # the web or sdk-minimal bundles past the name check.
  profiles ? [
    "headless"
    "sdk"
    "acp"
  ],
}:
let
  unwrapped = llm-agents.dsh;

  runner = writeShellApplication {
    name = "dsh-bwrap";
    runtimeInputs = [
      bubblewrap
      coreutils
    ];
    text = builtins.readFile ./dsh-bwrap.sh;
  };

  config = import ./config.nix {
    inherit
      lib
      formats
      runner
      mnemon
      profilePlugins
      ;
  };
  sessions = ./sessions.patch.yml;

  # dsh resolves its own dependencies first. Use private names for locally owned plugins.
  pluginNames = {
    stderr-log = "@mecattaf/stderr-log";
    jevcore = "jevcore-dsh";
    mnemon = "dsh-mnemon";
    opencode-zen-free = "@jiesou/dsh-opencode-zen-free-provider";
    kitty-native = "@agency/kitty-native";
  };
  selectedPackages =
    name:
    builtins.listToAttrs (
      map (plugin: {
        name = pluginNames.${plugin};
        value = dsh-plugins.${plugin};
      }) (profilePlugins.${name} or [ ])
    );
  nixProfiles =
    lib.mapAttrs
      (
        name: profile:
        profile
        // {
          packages = selectedPackages name;
          bundles = [
            "@deepseek-ai/dsh-base"
            "@deepseek-ai/dsh-headless"
          ]
          ++ map (plugin: pluginNames.${plugin}) (profilePlugins.${name} or [ ]);
        }
      )
      {
        mnemon = {
          patch = config.mnemon;
          # Gufo has no embeddings API. Keep the optional CLI probe local and
          # independent of inherited cloud/embedding configuration.
          env.MNEMON_EMBED_ENDPOINT = "http://127.0.0.1:11434";
        };
        zen = {
          patch = config.zen;
          env = { };
        };
        native = {
          # The bundle supplies its fully rendered immutable command path.
          patch = writeText "dsh-native.patch.yml" "[]\n";
          env = { };
        };
      };
  allowed = profiles ++ lib.attrNames nixProfiles;
in
assert lib.assertMsg (lib.all
  (
    name:
    builtins.elem name [
      "mnemon"
      "zen"
      "native"
    ]
  )
  (builtins.attrNames profilePlugins)
) "DSH plugins can be selected only for the declared mnemon, zen and native profiles";
assert lib.assertMsg
  (
    !(builtins.any (name: builtins.elem "opencode-zen-free" (profilePlugins.${name} or [ ])) [
      "mnemon"
      "native"
    ])
  )
  "The OpenCode Zen provider belongs in its dedicated zen profile, where credentials are re-enabled for it";
assert lib.assertMsg (
  !(builtins.any (name: builtins.elem "mnemon" (profilePlugins.${name} or [ ])) [
    "native"
  ])
) "Mnemon belongs in its dedicated profile, where the fleet memory policy is applied";
writeShellApplication {
  name = "dsh";
  # bwrap on PATH for the model's own commands; the sandbox itself uses the
  # absolute runner the policy pins.
  runtimeInputs = [
    bubblewrap
    coreutils
    findutils
  ];
  passthru = {
    inherit
      unwrapped
      runner
      sessions
      keyFiles
      nixProfiles
      profilePlugins
      ;
    profiles = allowed;
    plugins = dsh-plugins;
    mnemonPackage = mnemon;
    inherit (config)
      policy
      acp
      localProviders
      cloudProviders
      defaultRoute
      routes
      routeOverlays
      mnemonRows
      zen
      zenRows
      zenProvider
      smoke
      policyIds
      disabledIds
      ;
  };
  meta = {
    description = "DeepSeek Harness behind the fleet policy (Gemini, Groq, Mistral, Cohere, NVIDIA, Cloudflare Workers AI, Hugging Face, Cerebras, Vercel AI Gateway, OpenCode Zen and Gufo routes, hardened sandbox)";
    mainProgram = "dsh";
    inherit (unwrapped.meta) license platforms;
  };
  text = import ./wrapper.nix {
    inherit
      lib
      writeText
      unwrapped
      config
      sessions
      nixProfiles
      allowed
      keyFiles
      ;
  };
}
