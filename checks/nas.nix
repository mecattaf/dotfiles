{
  pkgs,
  self,
  lib,
}:
{
  nas-agent-host = import ../tests/nas-agent-host {
    inherit pkgs self lib;
  };

  nas-home-disk = import ../tests/nas-home-disk {
    inherit pkgs self lib;
  };

  nas-no-browser = import ../tests/nas-no-browser { inherit pkgs self; };

  nas-topology =
    let
      nas = self.nixosConfigurations.nas.config;
      lan = import ../lib/lan.nix;
      inherit (nas.services.adguardhome.settings.filtering) rewrites;
    in
    # extraInputRules exist only with nftables. With iptables the NAS shuts out
    # SSH and NFS (2026-08-01).
    assert nas.networking.nftables.enable;
    # AdGuard and the NAS's own host table agree on every .internal name. A
    # wildcard cannot appear in a host table.
    assert lib.all (r: r.answer == lan.nas) rewrites;
    assert lib.all (
      r: lib.hasPrefix "*." r.domain || lib.elem r.domain nas.networking.hosts.${lan.nas}
    ) rewrites;
    # Caddy waits, bounded, for its LAN address before it binds (#744).
    assert lib.any (
      step: lib.hasInfix "wait-caddy-lan" "${step}"
    ) nas.systemd.services.caddy.serviceConfig.ExecStartPre;
    pkgs.runCommand "nas-topology" { } ''touch "$out"'';
}
