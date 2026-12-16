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
    # Hardware definitions only; its NPU plane (a second XRT, FastFlowLM)
    # remains disabled below.
    inputs.nix-amd-ai.nixosModules.default
    # The XDNA2 NPU through the in-tree driver, opted into by
    # strix-coordinator only (Tom, 2026-12-12).
    ./strix-npu.nix
    # Accelerated inference/tooling packages from nix-strix-halo plus the one
    # noamsto-only GPU backend.
    ./strix-ai.nix
    # Typed model catalog, guarded store materialization, and host projections.
    ./local-models.nix
    ./gufo.nix
    # The on-demand embedding route on Gufo v0.33.0 (host-enabled).
    ./gufo-embedding.nix
    # Call transcription routes on Tom's two published extensions (host-enabled).
    ./gufo-nemotron-speech.nix
    ./d3-decision.nix
    # The utility-model seam (/print), independent of the engine.
    ./utility-model.nix
  ];

  config = {
    # Gufo deployment rows add their own complete model/sidecar/voice loans.
    services.local-models.artifacts = lib.optionals (config.myFleet.has "compute") [
      # The legacy per-run call-diarize comparison, outside Gufo (Tom, 2026-09-16).
      "vibevoice-asr-streaming-7b-bf16"
    ];

    # Gufo owns the local fleet endpoint; Halogen is retired.
    services.gufo = {
      enable = true;
      lanInterface = "enp191s0";
      # No alternate: Qwen3.8 27B left with the other models outside Tom's
      # keep set (2026-11-25). Flash-Next is the one text model.
      alternates = { };
      # The one voice (Tom, 2026-09-14): the K-2SO midway-B matched prefix and
      # its transcript. qwentts.cpp stays the live voice until Tom has listened
      # to Gufo's BF16 Base with it.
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
    hardware.amd-npu = {
      enable = false;
      enableNPU = false;
      enableFastFlowLM = false;
      enableLemonade = false;
      enableROCm = false;
      lemonade.user = "tom";
    };

    # Retired 2026-08-29 with the NPU decommission. The roster below is kept as
    # commented Nix rather than deleted — it is the exact shape a revival would
    # restore. Its catalog rows are now status = "retired" with archive receipts
    # in lib/local-models.nix; the runtime-owned weights under ~/.config/flm/models
    # were freed by explicit `flm remove` (they are not store paths, so nothing
    # about them is GC-reachable), after being rsynced to the NAS.
    #
    # The NAS archive of those weights (/mnt/nas/models/weights/flm/) was
    # deleted 2026-09-16 with every Gemma and Qwen3.6 row (Tom's ruling), so a
    # revival would re-pull rather than restore. Recovery = restore
    # modules/npu-llm.nix from git history and
    # re-import it above (deleted 2026-08-31 with the appliance tier, #270 —
    # its `services.npu-llm.enable = false` line went with it, since setting an
    # undeclared option fails eval) + uncomment the roster below + flip the
    # enables in hardware.amd-npu above + restore the catalog rows to canonical
    # (their backend value "npu" is retired-only in lib/local-model-backends.nix
    # and must be re-promoted) + `flm pull`. AGENTS.md rules FastFlowLM must never come back as part of the
    # CURRENT design (the coordinator's NPU, ./strix-npu.nix, is the in-tree
    # driver only); this block is the record of what a reversal would restore,
    # not an invitation.
    # services.npu-llm = {
    #   enable = true;
    #   models =
    #     lib.optionals (config.networking.hostName == "strix") [
    #       "gemma4-it:e4b"
    #       # gpt-oss:20b ruled out 2026-08-20 (old and outdated; dotfiles#229).
    #       # The catalog row is status = "retired"; the ~14G runtime-owned snapshot
    #       # under ~/.config/flm/models is freed by an explicit `flm remove`, not GC.
    #     ]
    #     ++ [
    #       # The drain's next OCR engine (24.3G, runtime-owned), carried on BOTH
    #       # boxes since its catalog row names both. Download stays the explicit
    #       # operator action `flm pull qwen3.6-moe:35b-a3b` — this module never
    #       # pulls — and it must be validated on OCR before any qwen3-vl / GPU-35B
    #       # removal that depends on it.
    #       "qwen3.6-moe:35b-a3b"
    #     ];
    # };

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
    # strix-coordinator overrides it with Linux 7.4-rc6 from its own held
    # input (hosts/strix-coordinator/default.nix); strix-worker keeps this.
    boot.kernelPackages =
      (import inputs.nixpkgs-kernel {
        inherit (pkgs.stdenv.hostPlatform) system;
        config.allowUnfree = true;
      }).linuxPackages_7_3;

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

    boot.extraModprobeConfig = "options mt7925e disable_aspm=1";

    # Hardware watchdog (sp5100_tco, /dev/watchdog0 — present but unfed until
    # now): systemd pets it at runtime; if the kernel ever hard-locks again
    # (this bug or the next one) the chip force-resets the box after 2m
    # instead of it sitting "on but dead" overnight until someone finds it —
    # the exact 2026-07-16 failure mode, twice. rebootTime bounds a hung
    # reboot/shutdown the same way.
    #
    # 2m, not 30s: on 2026-08-02 a hung NFS mount stalled PID 1 mid
    # `nixos-rebuild switch` past the old 30s window and the TCO hard-reset a
    # live, recoverable box. The mount is soft-bounded now (~15s worst case,
    # hosts/strix/nas-client.nix), so 2m keeps every plausible transient
    # stall inside the window while still catching real lockups within minutes,
    # not hours.
    systemd.settings.Manager = {
      RuntimeWatchdogSec = "2m";
      RebootWatchdogSec = "2m";
    };

  };
}
