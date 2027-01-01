{
  inputs,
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

    ./models.nix # which models are served and borrowed
    ./nas-client.nix # /mnt/nas NFS view and the NAS reachability tripwire
    ../../modules/strix-compute.nix
    ./impermanence.nix # tmpfs root, declared persistence, purge
  ];

  networking.hostName = "strix-coordinator";
  # Models are downloaded on the NAS and copied here, never downloaded here
  # (Tom, 2027-01-01). Every tool, Gufo included, fails at once if it tries.
  # The NAS library is readable at /mnt/library/weights.
  networking.hosts."0.0.0.0" = [
    "huggingface.co"
    "hf.co"
  ];
  myFleet.roles = [
    "compute"
  ];

  # No dotfiles checkout on the strix: raw dotfiles come from the Nix store.
  home-manager.users.tom.rawDotfiles.inStore = true;

  # Off while Immich is stopped (#935).
  myStrixCompute.immichMl.enable = false;

  # Both Strix configurations inherit the held PC kernel from modules/strix.nix.
  # Only the coordinator enables the XDNA2 driver and IOMMU passthrough.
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
  # Compute holds no operator credentials. Existing state is retired separately
  # after NAS session continuity and the sealed backup have been verified.
  mySecrets.enable = false;

  # With the iptables backend Tailscale's own chain accepts everything from
  # tailscale0 before the NixOS rules are read. With nftables they apply, so
  # the tailnet reaches SSH only and the "LAN only" ports stay on the LAN.
  networking.nftables.enable = true;
  networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 22 ];
}
