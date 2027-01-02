{
  description = "mecattaf NixOS fleet";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

    nixpkgs-fresh.url = "github:NixOS/nixpkgs/nixos-unstable-small";

    # The PC kernel of every host. A new series also changes linuxPackages_7_4
    # wherever it is named, and the prefix in checks/connectivity.nix.
    nixpkgs-kernel.url = "github:NixOS/nixpkgs/7beafaa6ea47239de3344326053a8e4208d1c327";

    # Keep the nightly overlay on its own tree-sitter dependencies.
    neovim-nightly = {
      url = "github:nix-community/neovim-nightly-overlay/13cb0050984b90b6bb61d9f88688dd9c86fb164d";
      inputs.neovim-src.url = "github:neovim/neovim/8cf55994e9803afcf0739339cfbd365f2db8810d";
    };

    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Use the upstream pnpm lock and package set for fixed-output dependencies.
    communications = {
      url = "git+https://github.com/agency-agency/communications?rev=0bc8eff809f87d4d9086a9c1ad59723c677705e8";
      inputs.home-manager.follows = "home-manager";
    };

    agency.url = "git+https://github.com/agency-agency/agency?rev=4adbd99e5f23ac478fabcabf0a5c42a47616ee11";

    nixos-hardware.url = "github:NixOS/nixos-hardware/master";

    agenix = {
      url = "github:ryantm/agenix";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.home-manager.follows = "home-manager";
    };

    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    llm-agents.url = "github:numtide/llm-agents.nix";
    # Zen needs OpenCode 1.19.6 until its isolation and discovery flags are ported.
    llm-agents-opencode.url = "github:numtide/llm-agents.nix/d70dfebdbd4616aa852fdb47c16588ec1ba8fc6f";

    # Update engine and SDK together. Verify in a fresh physical session.
    domicile.url = "github:cprussin/domicile/575c862c22b741aa7a30c5dbdd708fdf44b1f0c3";
    nix-amd-ai.url = "github:noamsto/nix-amd-ai";

    nix-strix-halo.url = "github:hellas-ai/nix-strix-halo";

    gufo.url = "github:gufo-org/gufo/6162ae2b8e6a1368fa421eddf60ecca300c2869d";

    call-diarization-gufo-extension = {
      url = "github:mecattaf/call-diarization-gufo-extension/3ca93a95f9ca8dae00dcbba3d69f03701fbfd15e";
      flake = false;
    };
    vibevoice-asr-gufo-extension = {
      url = "github:mecattaf/vibevoice-asr-gufo-extension/9c5b3e296efa90d17ae62c91b8ae27511163d766";
      flake = false;
    };

    qwen3-embedding-8b-gufo-extension = {
      url = "github:mecattaf/qwen3-embedding-8b-gufo-extension/0b2f6e0ebf736f0f9dabe04ea7e6133a8fefc9f0";
      flake = false;
    };
    # 0.7.0, the first release that reads HaloTQ.
    hy4-gufo-extension = {
      url = "github:franzmoca/hy4-gufo-extension/cdbdd68cc29870fee1f1fa11189d70297becd4f1";
      flake = false;
    };
    granite-gufo-extension = {
      url = "github:mecattaf/granite-gufo-extension/c8c1a71f2aa2b6326a3d5bf1da41dd743ec55f09";
      flake = false;
    };
    privacy-filter-gufo-extension = {
      url = "github:mecattaf/privacy-filter-gufo-extension/ecfb0a6cd09d33c9d885266af68b34f46d40bcc2";
      flake = false;
    };
    qwen3-guard-gufo-extension = {
      url = "github:mecattaf/qwen3-guard-gufo-extension/658bc6d8780c7d90ff298bd82f92786ae6238607";
      flake = false;
    };

    # Release 0.6.1, the revision reviewed in the Gufo extension registry.
    muse-glimmer-gufo-extension = {
      url = "github:franzmoca/muse-glimmer-gufo-extension/d13081140a96c32a291b989871da3e7aee9a6361";
      flake = false;
    };

    # Upstream default.nix builds the CLI with the fleet's nixpkgs.
    multi-gufo = {
      url = "github:rullopat/multi-gufo/4d2b1b7c7aa94cef21111be9e306418c7ca6d1a3";
      flake = false;
    };

    microvm = {
      url = "github:microvm-nix/microvm.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    inputs@{ self, nixpkgs, ... }:
    let
      system = "x86_64-linux";

      rollingInputOverrides = [
        {
          name = "nixpkgs-fresh";
          url = "github:NixOS/nixpkgs/nixos-unstable-small";
        }
        {
          name = "llm-agents";
          url = "github:numtide/llm-agents.nix";
        }
        {
          name = "nix-amd-ai";
          url = "github:noamsto/nix-amd-ai";
        }
        {
          name = "nix-strix-halo";
          url = "github:hellas-ai/nix-strix-halo";
        }
      ];

      overlays = import ./overlays/fleet.nix { inherit inputs system; };
      mkHost = import ./lib/mk-host.nix { inherit inputs system overlays; };
      pkgs = import nixpkgs {
        inherit system overlays;
        config.allowUnfree = true; # google-chrome
      };

      localModelCatalog = import ./lib/local-models.nix { lib = nixpkgs.lib; };

    in
    {
      lib.localModelCatalog = localModelCatalog;
      lib.modelGallery =
        let
          services = self.nixosConfigurations.strix-coordinator.config.services;
          # Which route serves an artifact, selected or not. The two call routes
          # are no rows of services.gufo.models while their block is off.
          routeOf = {
            "nemotron-3.5-transcribe-iq4-nl-reference" = "nemotron-3.5-transcribe";
            "vibevoice-asr-hf-reference" = "vibevoice-asr";
          }
          // nixpkgs.lib.mapAttrs' (
            route: row: nixpkgs.lib.nameValuePair row.artifact route
          ) services.gufo.models;
        in
        {
          artifacts = builtins.mapAttrs (id: artifact: {
            inherit (artifact) kind maker task;
            name = baseNameOf (
              if artifact.baseCheckpoint != null then artifact.baseCheckpoint.url else artifact.source.hfUrl
            );
            route = routeOf.${id} or null;
            bytes = builtins.foldl' (sum: file: sum + file.bytes) 0 artifact.source.files;
            selected = builtins.elem id services.local-models.artifacts;
          }) localModelCatalog.artifacts;
          routes = builtins.attrNames services.llama-swap.settings.models;
        };

      lib.rollingInputOverrides = rollingInputOverrides;

      overlays.default = import ./overlays {
        torchRocm = inputs.nix-strix-halo.packages.${system}.torch-rocm;
      };

      nixosConfigurations = builtins.mapAttrs mkHost (import ./hosts);

      packages.${system} = import ./pkgs {
        inherit
          self
          inputs
          system
          pkgs
          overlays
          ;
      };

      formatter.${system} = pkgs.nixfmt;

      devShells.${system} = (import ./lib/npu-shells.nix { inherit pkgs; }) // {
        default = pkgs.mkShell {
          packages = [
            inputs.agenix.packages.${system}.default # `agenix -e/-r`
          ]
          ++ (with pkgs; [
            nixfmt
            deadnix
            statix
            nil
            git
          ]);
        };
      };

      # External PS4 boot and VM builds stay opt-in.
      ps4Checks.${system} = {
        network-root = import ./tests/ps4-installer/netroot-vm.nix { inherit pkgs; };
        system = self.nixosConfigurations.ps4-dummy.config.system.build.toplevel;
      };

      checks.${system} = import ./checks {
        inherit
          self
          inputs
          pkgs
          system
          ;
      };
    };
}
