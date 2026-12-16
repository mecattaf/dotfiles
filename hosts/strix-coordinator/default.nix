{
  inputs,
  lib,
  pkgs,
  ...
}:
# Strix: permanent headless compute host, wired through BE550 to Freebox.
# Private DNS and storage use NAS; public routing is independent of NAS.
{
  imports = [
    ./hardware.nix
    ./disko.nix
    ./uplink-nas.nix

    ./nas-client.nix # /mnt/nas NFS view and the NAS reachability tripwire
    ./disk-floor.nix # disk floor tripwire and /tmp emptied at boot
    ../client/audio.nix
    ../../modules/strix-compute.nix
    ../../modules/keyring-autounlock.nix
    ./impermanence.nix # tmpfs root, declared persistence (one-shot boot only)
  ];

  networking.hostName = "strix-coordinator";
  myFleet.roles = [
    "compute"
  ];
  hardware.bluetooth.enable = lib.mkForce false;

  # No dotfiles checkout on the strix: raw dotfiles come from the Nix store.
  home-manager.users.tom.rawDotfiles.inStore = true;

  # No physical seat (headless in the closet); the Zenbook is the seat.
  # Agent services stay independent of any compositor.
  myDisplay.enable = false;
  myStrixCompute.immichMl.enable = true;

  # Linux 7.4-rc6 and the XDNA2 NPU on this host only (Tom, 2026-12-12: "npu
  # enablement can be realized by bumping on the strix halo (and only the
  # strix halo) to linux 7.4 rc6"). The kernel comes from the held
  # nixpkgs-kernel-coordinator input (flake.nix), not from nixpkgs-kernel,
  # which the NAS, the client and strix-worker keep at 7.3.4. Both changes
  # are boot-time state: live only after a supervised reboot.
  boot.kernelPackages =
    lib.mkForce
      (import inputs.nixpkgs-kernel-coordinator {
        inherit (pkgs.stdenv.hostPlatform) system;
        config.allowUnfree = true;
      }).linuxPackages_testing;
  myStrixCompute.npu.enable = true;

  # The NAS hosts Immich, Navidrome and every .internal front door (Caddy,
  # hosts/nas/front-door.nix). This host keeps its own enrolled Tailscale
  # identity as the independent recovery box (modules/fleet-transport.nix) and
  # the NFS client mount at the immutable /mnt/nas path.
  myNasClient.useRemoteStorage = true;

  services.utilityModel.enable = true;
  # The one embedding route behind llama-swap, loaded on demand and swapped
  # like every other route (Tom, 2026-11-10). Coordinator only.
  # Tom's published extension 0.2.0 on the same Gufo as every other route.
  services.gufo.models."qwen3-embedding-8b" = {
    modality = "embedding";
    artifact = "qwen3-embedding-8b-q8-gguf";
    serve = {
      gufoPackage = inputs.self.packages.${pkgs.stdenv.hostPlatform.system}.gufo-qwen3-embedding-8b;
      provider = "qwen3-embedding-8b";
    };
  };
  # Finished English calls use the native NVIDIA speaker/timestamp provider
  # through the existing demand-loaded Gufo supervisor (Tom, 2026-12-10).
  # Runtime qualification and deployment are separate from this declaration.
  # Tom, 2026-12-10: both vendors are offered. Microsoft VibeVoice-ASR (mean
  # noise, AOTriton, DFlash2 draft) is an explicit `--asr-model vibevoice-asr`
  # alternative; NVIDIA stays the call default.
  services.gufo-nemotron-speech = {
    enable = true;
    useForCalls = true;
    microsoft.offline.enable = true;
  };
  # Models outside Tom's keep set are retired (Tom, 2026-11-25: "qwen flash
  # next remains ... all the rest including qwen38-27b are OUT"): no SuperROC
  # abliterated route, no Hy-Memory route, no 27B ARA route.
  # Tom revived the original BF16 Hy-Memory checkpoint on 2026-12-04 for its
  # native Gufo extension. Keep its explicit loan without adding a route or
  # changing the production Qwen selection; borrowing remains an operator step.
  services.local-models.artifacts = [ "hy-memory-30b-a3b-bf16" ];
  # The one selected D3 runtime is native vllm-srun, alongside Gufo behind
  # llama-swap. The BF16 snapshot uses the same NAS Library/explicit loan path.
  # Declaring its loan set starts no worker and moves no model bytes.
  services.d3-decision = {
    enable = true;
    wanted = true;
    demand.enable = true;
  };
  # Compute holds no operator credentials. Existing state is retired separately
  # after NAS session continuity and the sealed backup have been verified.
  mySecrets.enable = false;

}
