{
  inputs,
  pkgs,
  ...
}:
let
  # The fleet's Gufo with one extension each.
  extended = inputs.self.packages.${pkgs.stdenv.hostPlatform.system};
in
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
      gufoPackage = extended.gufo-qwen3-embedding-8b;
      provider = "qwen3-embedding-8b";
    };
  };
  # Meta's INT4 weights with their draft, as the extension measured them on
  # this Gufo (v0.44.0). 262144 is the extension's default context.
  services.gufo.models."muse-glimmer-1.5-30b-int4" = {
    artifact = "muse-glimmer-1.5-30b-int4";
    dflashArtifact = "muse-glimmer-1.5-30b-int4-assistant";
    imageInput = true;
    serve = {
      gufoPackage = extended.gufo-muse-glimmer;
      provider = "muse-glimmer";
      context = 262144;
      sessions = 1;
    };
  };
  # Transcription with speakers, at most 20 minutes a request. Contexts and
  # request limit are the extension's measured ones, on Gufo v0.45.0; v0.44.0
  # has the same speech interface. A long request to the 30B outlasts its audio.
  services.gufo.models."dots-scribe-mini" = {
    modality = "asr";
    artifact = "dots.scribe-mini-bf16";
    responseHeaderSeconds = 3600;
    serve = {
      gufoPackage = extended.gufo-vibevoice-asr;
      provider = "dots-scribe-mini";
      context = 40960;
      maxRequestBytes = 268435456;
    };
  };
  services.gufo.models."dots-scribe" = {
    modality = "asr";
    artifact = "dots.scribe-30b-bf16";
    responseHeaderSeconds = 3600;
    serve = {
      gufoPackage = extended.gufo-vibevoice-asr;
      provider = "dots-scribe";
      context = 49152;
      maxRequestBytes = 268435456;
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
