{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (config.myFleet) has;
  seed = name: {
    file = ../secrets/${name}.age;
    owner = "tom";
    group = "users";
    mode = "600";
  };
  wifi = ../secrets/wifi-lan.age;
in
{
  imports = [ ./agent-credentials.nix ];

  options.mySecrets.enable = lib.mkEnableOption "agenix secret delivery on this host";

  config = lib.mkIf config.mySecrets.enable (
    lib.mkMerge [
      (lib.mkIf (has "seat" && builtins.pathExists wifi) {
        age.secrets.wifi-lan.file = wifi;
      })

      (lib.mkIf (has "brain" || has "seat") {
        age.secrets.ssh-user-key = seed "ssh-user-key";
        system.userActivationScripts.seedSshUserKey.text = ''
          key="$HOME/.ssh/id_ed25519"
          if [ -r "${config.age.secrets.ssh-user-key.path}" ]; then
            mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
            cp "${config.age.secrets.ssh-user-key.path}" "$key"
            chmod 600 "$key"
            ${pkgs.openssh}/bin/ssh-keygen -y -f "$key" > "$key.pub" 2>/dev/null || true
            chmod 644 "$key.pub" 2>/dev/null || true
          fi
        '';
      })

      (lib.mkIf (has "brain") {
        # The CLIs refresh their own writable copies. Seed only absent files.
        age.secrets = lib.genAttrs [
          "gh-hosts"
          "wrangler-config"
          "cloudflare-api-token"
          "codex-auth"
        ] seed;
        # The full-scope token reaches wrangler alone, never a login shell. Its
        # own OAuth login expires, so it cannot do without the token.
        nixpkgs.overlays = [
          (_: prev: {
            wrangler = prev.symlinkJoin {
              inherit (prev.wrangler) name meta;
              paths = [ prev.wrangler ];
              nativeBuildInputs = [ prev.makeWrapper ];
              postBuild = ''
                wrapProgram $out/bin/wrangler --run '
                  token="$HOME/.local/state/cloudflare/api-token"
                  if [ -z "''${CLOUDFLARE_API_TOKEN:-}" ] && [ -r "$token" ]; then
                    CLOUDFLARE_API_TOKEN="$(cat "$token")"
                    export CLOUDFLARE_API_TOKEN
                  fi
                  unset token'
              '';
            };
          })
        ];

        system.userActivationScripts.seedOperatorCreds.text = ''
          gh="$HOME/.config/gh/hosts.yml"
          if [ ! -e "$gh" ] && [ -r "${config.age.secrets.gh-hosts.path}" ]; then
            mkdir -p "$HOME/.config/gh"
            cp "${config.age.secrets.gh-hosts.path}" "$gh"
            chmod 600 "$gh"
          fi
          wr="$HOME/.config/.wrangler/config/default.toml"
          if [ ! -e "$wr" ] && [ -r "${config.age.secrets.wrangler-config.path}" ]; then
            mkdir -p "$HOME/.config/.wrangler/config"
            cp "${config.age.secrets.wrangler-config.path}" "$wr"
            chmod 600 "$wr"
          fi
          cf="$HOME/.local/state/cloudflare/api-token"
          if [ ! -e "$cf" ] && [ -r "${config.age.secrets.cloudflare-api-token.path}" ]; then
            mkdir -p "$HOME/.local/state/cloudflare"
            chmod 700 "$HOME/.local/state/cloudflare"
            cp "${config.age.secrets.cloudflare-api-token.path}" "$cf"
            chmod 600 "$cf"
          fi
        '';

        system.userActivationScripts.seedCodexAuth.text = ''
          auth="$HOME/.codex/auth.json"
          if [ ! -e "$auth" ] && [ -r "${config.age.secrets.codex-auth.path}" ]; then
            mkdir -p "$HOME/.codex"
            cp "${config.age.secrets.codex-auth.path}" "$auth"
            chmod 600 "$auth"
          fi
        '';
      })
    ]
  );
}
