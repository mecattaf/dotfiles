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
    in
    # extraInputRules exist only with nftables. With iptables the NAS shuts out
    # SSH and NFS (2026-08-01).
    assert nas.networking.nftables.enable;
    pkgs.runCommand "nas-topology" { } ''touch "$out"'';
}
