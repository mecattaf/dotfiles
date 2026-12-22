{
  config,
  lib,
  osConfig,
  pkgs,
  ...
}:
let
  cfg = config.programs.dsh;
  link = config.lib.rawDotfiles.link;
  slots = import ../pkgs/dsh/credentials.nix { inherit lib; };
  # Preserve slot numbers when a credential is absent or withheld.
  keyFile = name: lib.attrByPath [ "age" "secrets" name "path" ] "" osConfig;
in
{
  options.programs.dsh.enable = lib.mkOption {
    type = lib.types.bool;
    # Harnesses and their credentials follow the brain role to the NAS.
    default = osConfig.myFleet.has "brain";
    description = "Install the fleet's wrapped dsh (pkgs/dsh).";
  };
  options.programs.dsh.plugins = lib.mkOption {
    type = lib.types.attrsOf (lib.types.listOf (lib.types.enum (builtins.attrNames pkgs.dsh-plugins)));
    default = pkgs.dsh.profilePlugins;
    description = "Nix-delivered plugins selected by each hand-run DSH profile.";
  };

  config = lib.mkIf cfg.enable {
    home.packages = [
      (pkgs.dsh.override {
        keyFiles = lib.mapAttrs (_: map keyFile) slots;
        profilePlugins = cfg.plugins;
      })
      pkgs.mnemon
    ];

    # dsh reads $DSH_HOME/AGENTS.md, then ~/.agents/AGENTS.md. The ~/.agents
    # copy survives any DSH_HOME and gives dsh agents the same runtime-test
    # rule Codex gets through ~/.codex/AGENTS.md (home/home.nix). Skills are
    # not delivered from dotfiles (2026-12-08).
    home.file.".agents/AGENTS.md".source = link "agent-runtime-rules.md";
  };
}
