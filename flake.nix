{
  description = "mecattaf — NAS, client, strix-coordinator and strix-worker.";

  inputs = {
    # Unstable: Strix Halo (gfx1151) wants fresh kernels + Mesa.
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

    # Keep fast-moving leaves separate from the reviewed Mesa and ROCm base.
    # The unstable-small input also supplies Kitty build tools. Keep kernels out.
    nixpkgs-fresh.url = "github:NixOS/nixpkgs/nixos-unstable-small";

    # All PC hosts use the same released kernel, held independently of
    # userspace and rolling updates. Move this revision, checks.flake-lock
    # and the version in checks.fleet-connectivity together. Supervise each
    # reboot. The PS4 boots its own external kernel.
    nixpkgs-kernel.url = "github:NixOS/nixpkgs/7beafaa6ea47239de3344326053a8e4208d1c327";

    # nixpkgs-stable — the NAS userspace base (issue #135 ruling).
    # Its kernel follows the fleet's current series from nixpkgs-kernel
    # (Tom, 2026-10-23, #584); ./hosts/nas/kernel.nix owns that exception.
    # Bump the stable userspace deliberately with
    # `nix flake update nixpkgs-stable`.
    nixpkgs-stable.url = "github:NixOS/nixpkgs/nixos-26.11";

    # One Neovim 0.13 source on the NAS and client, without moving either
    # host's nixpkgs. It came in for the retired `:connect ssh://` editor; the
    # Neovim config is measured on this pin.
    # Consume the nightly package with its own dependency pin: applying its
    # overlay to the NAS's older tree-sitter can break its fixed-output hash.
    neovim-nightly = {
      url = "github:nix-community/neovim-nightly-overlay/13cb0050984b90b6bb61d9f88688dd9c86fb164d";
      inputs.neovim-src.url = "github:neovim/neovim/8cf55994e9803afcf0739339cfbd365f2db8810d";
    };

    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Stable Home Manager is isolated to the NAS's nixos-26.11 base.
    home-manager-nas = {
      url = "github:nix-community/home-manager/release-26.11";
      inputs.nixpkgs.follows = "nixpkgs-stable";
    };

    # Communications: the user service (cordis: crm and mail over one SQLite),
    # its CLIs and Home Manager module (home/communications.nix). Pinned by rev,
    # with no nixpkgs.follows: its pnpm-deps hash is fixed against its own lock,
    # and following our nixpkgs swaps in a pnpm whose fetch hashes differently
    # (a fresh-store hash mismatch, measured on the retired Projects CLI on
    # 2026-10-25). Its home-manager input only feeds its checks, so it follows
    # ours.
    communications = {
      url = "git+https://github.com/agency-agency/communications?rev=0bc8eff809f87d4d9086a9c1ad59723c677705e8";
      inputs.home-manager.follows = "home-manager";
    };

    # agency: the core, its `agency` command and its plugin manager
    # (home/agency.nix). Pinned by rev like communications, and for the same
    # reason no nixpkgs.follows: its pnpm-deps hash is fixed against its own
    # nixpkgs (Node 24.22.3; pnpm_11 overridden to 11.28.5). It has no other input.
    agency.url = "git+https://github.com/agency-agency/agency?rev=010ac69a5e983346f4030fa21c99c44e3cf23f0d";

    # Per-device hardware quirks. No nixpkgs.follows — it's just module files.
    nixos-hardware.url = "github:NixOS/nixos-hardware/master";

    # Secrets — agenix (host-level; SSH host key = decryption identity).
    agenix = {
      url = "github:ryantm/agenix";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.home-manager.follows = "home-manager";
    };

    # Declarative disk partitioning (drives nixos-anywhere). Only hosts that define
    # disko.devices are partitioned; the module is inert elsewhere.
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Seed requireFile fonts from nas:/mnt/fast/fonts/{apple,anthropic}.
    # Vendor downloads can change in place. Keep SF Pro and Liga SF Mono
    # for rollback, and verify any terminal font change in Kitty itself.

    # Use the upstream minimal Git AI package. Only its commands enter PATH.
    git-ai = {
      url = "github:git-ai-project/git-ai";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.flake-utils.follows = "flake-utils";
    };

    # Select agent tools in home/agent-tools.nix. Keep their own nixpkgs
    # for upstream binary cache hits. Codex follows this input.
    llm-agents.url = "github:numtide/llm-agents.nix";
    # Hold OpenCode at 1.19.6 outside rolling updates until zen works
    # against a real account without the CLI options removed in 2.x.
    llm-agents-opencode.url = "github:numtide/llm-agents.nix/d70dfebdbd4616aa852fdb47c16588ec1ba8fc6f";

    flake-utils.url = "github:numtide/flake-utils";

    deploy-rs = {
      url = "github:serokell/deploy-rs";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.utils.follows = "flake-utils";
    };

    # Pin stable for the official optimized engine and matching SDK.
    # A new engine needs a fresh physical Domicile session.
    domicile.url = "github:cprussin/domicile/575c862c22b741aa7a30c5dbdd708fdf44b1f0c3";
    # Keep upstream nixpkgs for cached stable-diffusion-cpp-rocm.
    # The coordinator uses in-tree amdxdna, with the AI overlay's NPU disabled.
    nix-amd-ai.url = "github:noamsto/nix-amd-ai";

    # Consume the gfx1151 packages directly to preserve their provider graph
    # and cache hits. Gufo links its own XRT.
    nix-strix-halo.url = "github:hellas-ai/nix-strix-halo";

    # Gufo v0.44.0. Keep upstream's qualified nixpkgs and ROCm together.
    gufo.url = "github:gufo-org/gufo/6162ae2b8e6a1368fa421eddf60ecca300c2869d";

    # The 0.1.2 call-transcription candidates, loaded as modules by
    # that Gufo (pkgs/gufo-with-extension.nix). To update one, change its
    # revision here and run `nix flake lock`.
    call-diarization-gufo-extension = {
      url = "github:mecattaf/call-diarization-gufo-extension/3ca93a95f9ca8dae00dcbba3d69f03701fbfd15e";
      flake = false;
    };
    vibevoice-asr-gufo-extension = {
      url = "github:mecattaf/vibevoice-asr-gufo-extension/d4c86e3c0c9773f72d202eb168bf90c6c7f9e271";
      flake = false;
    };

    # Tom's published embedding extension (release 0.2.0), loaded the same way
    # for the one on-demand embedding route.
    qwen3-embedding-8b-gufo-extension = {
      url = "github:mecattaf/qwen3-embedding-8b-gufo-extension/0b2f6e0ebf736f0f9dabe04ea7e6133a8fefc9f0";
      flake = false;
    };

    # The canceled Donnerkeule/TP2 inputs and update mechanism are retired (#698).

    # Ephemeral guests use declaredRunner. Persistent guests also need
    # modules/microvm-host.nix.
    microvm = {
      url = "github:microvm-nix/microvm.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      ...
    }@inputs:
    let
      system = "x86_64-linux";

      # Resolve each allowed input once per explicit candidate. Keep Mesa and kernels pinned.
      rollingInputOverrides = [
        {
          name = "nixpkgs-fresh";
          # unstable-small since 2026-08-30 — must match the input URL above.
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

      # One hardened operational SSH path for deploy-rs.
      fleetDeploySshOpts = [
        "-F"
        "/dev/null"
        "-o"
        "BatchMode=yes"
        "-o"
        "PasswordAuthentication=no"
        "-o"
        "KbdInteractiveAuthentication=no"
        "-o"
        "IdentitiesOnly=yes"
        "-o"
        "IdentityAgent=none"
        "-o"
        "ForwardAgent=no"
        "-o"
        "ClearAllForwardings=yes"
        "-o"
        "StrictHostKeyChecking=yes"
        "-o"
        "UserKnownHostsFile=/etc/ssh/ssh_known_hosts"
        "-o"
        # Fleet hostnames resolve through MagicDNS or the NAS's direct /etc/hosts
        # mapping. Force IPv4 so deploy-rs never selects a link-local AAAA record.
        "AddressFamily=inet"
        "-o"
        "ConnectTimeout=10"
        "-o"
        "ConnectionAttempts=1"
        "-o"
        "ServerAliveInterval=15"
        "-o"
        "ServerAliveCountMax=3"
        "-i"
        "/run/agenix/ssh-user-key"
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
        in
        {
          artifacts = builtins.mapAttrs (id: artifact: {
            inherit (artifact) kind;
            bytes = builtins.foldl' (sum: file: sum + file.bytes) 0 artifact.source.files;
            selected = builtins.elem id services.local-models.artifacts;
          }) localModelCatalog.artifacts;
          routes = builtins.attrNames services.llama-swap.settings.models;
        };

      # Expose the reviewed list to fleet tooling.
      lib.rollingInputOverrides = rollingInputOverrides;

      overlays.default = import ./overlays {
        torchRocm = inputs.nix-strix-halo.packages.${system}.torch-rocm;
      };

      nixosConfigurations = builtins.mapAttrs mkHost (import ./hosts { inherit inputs; });

      deploy = {
        sshUser = "root";
        user = "root";
        sshOpts = fleetDeploySshOpts;
        autoRollback = true;
        magicRollback = true;
        remoteBuild = false; # every selected profile is built locally on strix
        fastConnection = false; # let each destination substitute from the public caches
        activationTimeout = 1200;
        confirmTimeout = 90;

        nodes =
          nixpkgs.lib.genAttrs
            [
              "client"
              "nas"
              "ps4-dummy"
              "strix-coordinator"
              "strix-worker"
            ]
            (host: {
              # Canonical names, every one: `nas` and `strix` through the
              # direct hosts pins, `worker` and `client` through
              # modules/fleet-hosts.nix (the worker's static 10.42.0.5, the
              # client's NAS-pinned DHCP lease 10.42.0.16). Every name is a
              # registry alias, so the host key stays pinned.
              hostname = host;
              sshOpts = fleetDeploySshOpts;
              profiles.system.path =
                inputs.deploy-rs.lib.${system}.activate.nixos
                  self.nixosConfigurations.${host};
            });
      };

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

      devShells.${system}.default = pkgs.mkShell {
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

      # PS4 checks that compile a PS4 kernel. They are outside `checks` on
      # purpose: `nix flake check` and the active-host qualification must not
      # build one. Run on purpose: nix build .#ps4Checks.x86_64-linux.network-root
      # (needs a builder with kvm and nixos-test).
      ps4Checks.${system} = {
        network-root = import ./tests/ps4-installer/netroot-vm.nix { inherit pkgs; };
      }
      # deploy-rs's two checks build the system of every node they are given,
      # PS4 kernel included, so the PS4 node's copies are here, not in `checks`.
      // nixpkgs.lib.mapAttrs' (name: nixpkgs.lib.nameValuePair "ps4-dummy-${name}") (
        inputs.deploy-rs.lib.${system}.deployChecks (
          self.deploy // { nodes = { inherit (self.deploy.nodes) ps4-dummy; }; }
        )
      );

      checks.${system} =
        import ./checks {
          inherit
            self
            inputs
            pkgs
            system
            ;
        }
        // inputs.deploy-rs.lib.${system}.deployChecks (
          self.deploy // { nodes = removeAttrs self.deploy.nodes [ "ps4-dummy" ]; }
        );
    };
}
