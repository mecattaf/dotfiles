{ inputs, system }:
[
  inputs.self.overlays.default
  (final: prev: {
    # Keep the native wrapper while sourcing the editor and its version together.
    neovim-unwrapped = inputs.neovim-nightly.packages.${system}.default.overrideAttrs (_: {
      version = "0.13.0-nightly+${inputs.neovim-nightly.inputs.neovim-src.shortRev}";
      src = inputs.neovim-nightly.inputs.neovim-src;
    });

    llm-agents =
      let
        agents = inputs.llm-agents.packages.${system};
      in
      agents
      // (import ../pkgs/agent-cli-updates.nix {
        inherit (final) lib fetchurl;
        inherit agents;
      })
      // {
        inherit (inputs.llm-agents-opencode.packages.${system}) opencode;
      };

    kitty = import ../pkgs/kitty.nix {
      pkgs = prev;

      # Only the build tools come from the newer pin.
      go = inputs.nixpkgs-fresh.legacyPackages.${system}.go_1_26;
      shaderSlang = inputs.nixpkgs-fresh.legacyPackages.${system}.shader-slang;
    };
    # kitty-scrollback.nvim 9.3.1 runs a `]]` in the window title as Lua on the
    # seat, and an hc window's title is set by NAS programs. Upstream fix, open
    # as mikesmithgh/kitty-scrollback.nvim#378 (0ad084fc); drop it once released.
    vimPlugins = prev.vimPlugins.extend (
      _: vprev: {
        kitty-scrollback-nvim = vprev.kitty-scrollback-nvim.overrideAttrs (old: {
          patches = (old.patches or [ ]) ++ [ ../pkgs/kitty-scrollback-nvim-title.patch ];
        });
      }
    );
    sfmono-liga = final.callPackage ../pkgs/sfmono-liga.nix { };
    sf-pro = final.callPackage ../pkgs/sf-pro.nix { };
    anthropic-mono-nerd = final.callPackage ../pkgs/anthropic-mono-nerd.nix { };
    anthropic-ui = final.callPackage ../pkgs/anthropic-ui.nix { };
    anthropic-webfonts = final.callPackage ../pkgs/anthropic-webfonts.nix { };
    fontbuilder = final.callPackage ../pkgs/fontbuilder { };
  })

  (
    _final: _prev:
    let
      fresh = import inputs.nixpkgs-fresh {
        inherit system;
        config.allowUnfree = true;
      };
    in
    {
      inherit (fresh)
        google-chrome
        uv
        fish
        tailscale
        ;
    }
  )
]
