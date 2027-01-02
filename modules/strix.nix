{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
{
  imports = [
    # Framework Desktop / Ryzen AI Max 300 series (gfx1151). Pulls amd cpu+gpu+ssd tuning.
    inputs.nixos-hardware.nixosModules.framework-desktop-amd-ai-max-300-series
    # The XDNA2 NPU through the in-tree driver, opted into by
    # strix-coordinator only (Tom, 2026-12-12).
    ./strix-npu.nix
    # amdtop and the GPU firmware from nix-strix-halo.
    ./strix-ai.nix
    # Typed model catalog, guarded store materialization, and host projections.
    ./local-models.nix
    ./gufo.nix
    # Call transcription routes on Tom's two published extensions (host-enabled).
    ./gufo-nemotron-speech.nix
    # The utility-model seam (/print), independent of the engine.
    ./utility-model.nix
  ];

  config = {
    # Gufo owns the local fleet endpoint; Halogen is retired. Its deployment
    # rows add their own complete model/sidecar/voice loans.
    services.gufo = {
      enable = true;
      lanInterface = "enp191s0";
      # No alternate: Qwen3.8 27B left with the other models outside Tom's
      # keep set (2026-11-25). Flash-Next is the one text model.
      alternates = { };
      # The one voice (Tom, 2026-09-14): the K-2SO midway-B matched prefix and
      # its transcript.
      tts.voices.k2so = {
        artifact = "qwen-k2so-midway-b";
        wav = "b-prefix.wav";
        text = "b-prefix.txt";
      };
    };

    # Without the NPU opt-in (./strix-npu.nix) the in-tree driver stays
    # blacklisted, as decommissioned on 2026-08-29: with the IOMMU off its
    # probe fails anyway (no IOMMU group).
    boot.blacklistedKernelModules = lib.optionals (!config.myStrixCompute.npu.enable) [ "amdxdna" ];
    # uv and npm fetch prebuilt binaries.
    programs.nix-ld.enable = true;

    # The gfx1151 ROCm graph contains several split Composable Kernel derivations,
    # each of which honors NIX_BUILD_CORES internally. Leaving both knobs at the
    # 32-thread defaults allowed up to 32 derivations with 32 compiler processes
    # apiece and exhausted 128 GiB during the first MLX build. Four eight-core
    # jobs keep all 32 hardware threads useful without multiplying parallelism.
    nix.settings = {
      max-jobs = 4;
      cores = 8;
    };

    # The held kernel input (flake.nix, nixpkgs-kernel), never nixpkgs-fresh.
    boot.kernelPackages =
      (import inputs.nixpkgs-kernel {
        inherit (pkgs.stdenv.hostPlatform) system;
        config.allowUnfree = true;
      }).linuxPackages_7_4;

    # The NPU opt-in (./strix-npu.nix) replaces `amd_iommu=off` with
    # `iommu=pt`: amdxdna needs the IOMMU, the GPU keeps an identity mapping.
    boot.kernelParams = [
      "amdgpu.gttsize=126976"
    ]
    ++ lib.optional (!config.myStrixCompute.npu.enable) "amd_iommu=off"
    ++ [
      "ttm.pages_limit=33554432"
      "watchdog.stop_on_reboot=0"
    ];

    # Hardware watchdog (sp5100_tco, /dev/watchdog0 — present but unfed until
    # now): systemd pets it at runtime; if the kernel ever hard-locks again
    # (this bug or the next one) the chip force-resets the box after 2m
    # instead of it sitting "on but dead" overnight until someone finds it —
    # the exact 2026-07-16 failure mode, twice. rebootTime bounds a hung
    # reboot/shutdown the same way.
    #
    # 2m, not 30s: on 2026-08-02 a hung NFS mount stalled PID 1 mid
    # `nixos-rebuild switch` past the old 30s window and the TCO hard-reset a
    # live, recoverable box. The mount is soft-bounded now (~70s worst case,
    # hosts/strix-coordinator/nas-client.nix), so 2m keeps every plausible
    # transient stall inside the window while still catching real lockups
    # within minutes, not hours.
    systemd.settings.Manager = {
      RuntimeWatchdogSec = "2m";
      RebootWatchdogSec = "2m";
    };

  };
}
