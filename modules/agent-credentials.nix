{ config, lib, ... }:
let
  cfg = config.mySecrets;
  inherit (config.myFleet) has;
  slots = import ../pkgs/dsh/credentials.nix { inherit lib; };
  required = builtins.removeAttrs slots [
    "CLOUDFLARE_WORKERS_AI_TOKEN"
    "SUBQ_API_KEY"
  ];
  ciphertext = name: ../secrets/${name}.age;
  available = name: builtins.pathExists (ciphertext name);
  agentKeys =
    lib.concatLists (builtins.attrValues required)
    ++ lib.optionals cfg.cloudflareWorkersAi.enable slots.CLOUDFLARE_WORKERS_AI_TOKEN
    ++ lib.filter available slots.SUBQ_API_KEY
    ++ [
      # Client credentials follow the agent host independently of the media servers.
      "immich-api-key"
      "navidrome-credentials"
      "openrouter-token" # seats balance probe
      "grok-api-key-1" # retained without a dsh route
      # OpenCode Zen: no dsh route, still read by seats.
      "opencode-zen-key-1"
      "opencode-zen-key-2"
      "opencode-zen-key-3"
      "opencode-zen-key-4"
    ];
in
{
  options.mySecrets.cloudflareWorkersAi.enable = lib.mkEnableOption ''
    delivery of the metered Cloudflare Workers AI token to the dsh wrapper
    (Tom's consent to Workers AI charges past 10,000 neurons a day)'';

  config.age.secrets = lib.mkIf cfg.enable (
    lib.genAttrs
      (
        lib.optionals (has "brain") agentKeys
        # library-fetch and hf share a Hub token distinct from dsh inference.
        ++ lib.optional ((has "brain" || has "router") && available "huggingface-token") "huggingface-token"
      )
      (name: {
        file = ciphertext name;
        owner = "tom";
        group = "users";
        mode = "400";
      })
  );
}
