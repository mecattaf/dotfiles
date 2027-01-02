{ inputs, system }:
[
  inputs.self.overlays.default
  (final: _prev: {
    llm-agents = inputs.llm-agents.packages.${system};

    sfmono-liga = final.callPackage ../pkgs/sfmono-liga.nix { };
    sf-pro = final.callPackage ../pkgs/sf-pro.nix { };
    anthropic-mono-nerd = final.callPackage ../pkgs/anthropic-mono-nerd.nix { };
    anthropic-ui = final.callPackage ../pkgs/anthropic-ui.nix { };
    anthropic-webfonts = final.callPackage ../pkgs/anthropic-webfonts.nix { };
    fontbuilder = final.callPackage ../pkgs/fontbuilder { };
  })

  (
    final: _prev:
    let
      fresh = import inputs.nixpkgs-fresh {
        inherit system;
        config.allowUnfree = true;
      };
      names = import ../lib/rolling.nix;
      pick = list: inputs.nixpkgs.lib.getAttrs list fresh;
    in
    pick names.packages
    // {
      # The fleet's packages, with the listed commands at their newest version.
      rolling = final // pick names.commands;
    }
  )
]
