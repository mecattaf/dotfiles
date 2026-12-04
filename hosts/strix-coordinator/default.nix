{
  lib,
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
    ./atuin.nix # retained import; its brain role gate now disables the server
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

  # The NAS hosts Immich, Navidrome and every .internal front door (Caddy,
  # hosts/nas/front-door.nix). This host keeps its own enrolled Tailscale
  # identity as the independent recovery box (modules/fleet-transport.nix) and
  # the NFS client mount at the immutable /mnt/nas path.
  myNasClient.useRemoteStorage = true;

  services.utilityModel.enable = true;
  # Tom, 2026-12-04: prepare the Hy-Memory NPU comparison. This prepared
  # configuration has not been applied; current kernel parameters differ.
  # The pinned module supplies amdxdna, XRT discovery, udev and PAM memlock.
  # Its FLM 0.9.45 predates Hy-Memory, so the verified 1.0.14 runtime remains
  # an isolated manual experiment, with no server or runtime model download.
  hardware.amd-npu = {
    enable = true;
    enableNPU = true;
    enableImageGen = false;
  };
  # The one embedding route behind llama-swap, loaded on demand and swapped
  # like every other route (Tom, 2026-11-10). Coordinator only.
  services.gufo-embedding.enable = true;
  # Models outside Tom's keep set are retired (Tom, 2026-11-25: "qwen flash
  # next remains ... all the rest including qwen38-27b are OUT"): no SuperROC
  # abliterated route, no Hy-Memory route, no 27B ARA route.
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
