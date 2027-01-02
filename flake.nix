{
  description = "mecattaf NixOS fleet";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

    # Names only: lib/rolling.nix lists what the nightly update moves, and the
    # versions live in its lock on the NAS.
    nixpkgs-fresh.url = "github:NixOS/nixpkgs/nixos-unstable-small";

    # The PC kernel of every host. A new series also changes linuxPackages_7_4
    # wherever it is named, and the prefix in checks/connectivity.nix.
    nixpkgs-kernel.url = "github:NixOS/nixpkgs/7beafaa6ea47239de3344326053a8e4208d1c327";

    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Use the upstream pnpm lock and package set for fixed-output dependencies.
    communications = {
      url = "git+https://github.com/agency-agency/communications?rev=0bc8eff809f87d4d9086a9c1ad59723c677705e8";
      inputs.home-manager.follows = "home-manager";
    };

    agency.url = "git+https://github.com/agency-agency/agency";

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

    # The branch upstream moves at each published release.
    domicile.url = "github:cprussin/domicile/release";

    nix-strix-halo.url = "github:hellas-ai/nix-strix-halo";

    gufo.url = "github:gufo-org/gufo";

    call-diarization-gufo-extension = {
      url = "github:mecattaf/call-diarization-gufo-extension";
      flake = false;
    };
    vibevoice-asr-gufo-extension = {
      url = "github:mecattaf/vibevoice-asr-gufo-extension";
      flake = false;
    };

    qwen3-embedding-8b-gufo-extension = {
      url = "github:mecattaf/qwen3-embedding-8b-gufo-extension";
      flake = false;
    };
    hy4-gufo-extension = {
      url = "github:franzmoca/hy4-gufo-extension";
      flake = false;
    };
    granite-gufo-extension = {
      url = "github:mecattaf/granite-gufo-extension";
      flake = false;
    };
    privacy-filter-gufo-extension = {
      url = "github:mecattaf/privacy-filter-gufo-extension";
      flake = false;
    };
    qwen3-guard-gufo-extension = {
      url = "github:mecattaf/qwen3-guard-gufo-extension";
      flake = false;
    };

    muse-glimmer-gufo-extension = {
      url = "github:franzmoca/muse-glimmer-gufo-extension";
      flake = false;
    };

    # Upstream default.nix builds the CLI with the fleet's nixpkgs.
    multi-gufo = {
      url = "github:rullopat/multi-gufo";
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
