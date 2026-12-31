{ lan, ... }:
{
  # Keep the profile ID so NetworkManager updates the installed profile in place.
  networking.networkmanager.ensureProfiles.profiles.coordinator-fast-lane = {
    connection = {
      id = "coordinator-fast-lane";
      type = "ethernet";
      interface-name = "enp1s0";
      autoconnect = true;
      autoconnect-priority = 100;
    };
    ipv4 = {
      method = "manual";
      address1 = "${lan.nas}/24";
      gateway = lan.be550;
      ignore-auto-dns = true;
    };
    ipv6.method = "disabled";
  };

  # 2026-10-25: the SN7100 in the second M.2 moved the AQC113 (atlantic,
  # ec:1a:c3:04:9d:54) from PCI 01:00.0 to 02:00.0; udev named it enp2s0 and
  # orphaned every enp1s0-bound router setting (the profile above, dnsmasq,
  # the firewall). Pin the LAN name by permanent MAC (T-51).
  systemd.network.links."10-lan" = {
    matchConfig.PermanentMACAddress = "ec:1a:c3:04:9d:54";
    linkConfig = {
      Name = "enp1s0";
      # Tailscale's advice for an exit node and subnet router (#919).
      GenericReceiveOffloadUDPForwarding = true;
    };
  };

  # The NAS reaches Immich ML over the LAN; the twins use their own fleet links.
  networking.nftables.enable = true;
  networking.firewall.extraInputRules = ''
    ip saddr ${lan.client} tcp dport 22 accept comment "Zenbook SSH"
    ip saddr ${lan.strix-coordinator} tcp dport 22 accept comment "strix SSH"
  '';
}
