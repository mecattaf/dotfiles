{
  config,
  lib,
  lan,
  ...
}:
# Returning Framework Desktop, adapted from 135e0ff9^:hosts/worker.
# Confirm the wired NIC MAC and interface name at installation.
{
  imports = [
    ./hardware.nix
    ./disko.nix
    ../../modules/strix-compute.nix
  ];
  networking.hostName = "strix-worker";
  myFleet.roles = [ "compute" ];
  # Dormant and LAN-only. Verify the replacement MAC before enrollment.
  services.tailscale.enable = false;
  mySecrets.enable = false;
  # First boot must use the reviewed closure's helpers, not the retired
  # worker's checkout (or a network bootstrap of main).
  home-manager.users.tom.rawDotfiles.inStore = true;
  # Offline installation must not change the coordinator's EFI NVRAM. bootctl
  # still installs EFI/BOOT/BOOTX64.EFI on the worker's own ESP for first boot.
  boot.loader.efi.canTouchEfiVariables = lib.mkForce false;
  fileSystems."/mnt/nas/documents" = {
    device = "nas:/documents";
    fsType = "nfs4";
    options = config.fileSystems."/mnt/library".options;
  };
  boot.blacklistedKernelModules = [ "mt7925e" ];
  networking.networkmanager.unmanaged = [ "interface-name:wlp192s0" ];
  networking.networkmanager.logLevel = "INFO";
  # As on the coordinator (hosts/strix-coordinator/uplink-nas.nix).
  networking.networkmanager.settings.main.no-auto-default = "*";
  networking.networkmanager.ensureProfiles.profiles.lan = {
    connection = {
      id = "strix-worker-lan";
      type = "ethernet";
      interface-name = "enp191s0";
      autoconnect = true;
      autoconnect-priority = 200;
    };
    ipv4 = {
      method = "manual";
      address1 = "${lan.strix-worker}/24";
      gateway = lan.be550;
      dns = lan.nas;
      ignore-auto-dns = true;
      route-metric = 100;
      # Keep 10.42.0.0/24 on the main table ahead of any Tailscale table 52;
      # same rule as the coordinator's LAN profile
      # (hosts/strix-coordinator/uplink-nas.nix). Inert without Tailscale.
      routing-rule1 = "priority 2500 to ${lan.subnet} table 254";
    };
    ipv6.method = "disabled";
  };
}
