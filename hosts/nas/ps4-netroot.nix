{
  config,
  lib,
  pkgs,
  lan,
  ...
}:
# The NAS side of the original-2013 PS4 (CUH-1003A, FW 13.52) running NixOS
# over NFS. On 2026-12-04 the console first booted Linux with these pieces
# created by hand at runtime (exportfs -i, nft add rule, a python server in a
# shell). A NAS reboot or a firewall reload would have dropped the running
# console's root filesystem, so they are declared here.
#
# Boot chain, for orientation: PlayStation OS -> WebKitty page served below ->
# GoldHEN -> ps4-linux-loader (diag2) -> feeRnt 6.15.4 kernel, which mounts
# the root below itself (root=/dev/nfs, ip=10.42.0.201) with NFSv3 over TCP
# on fixed ports 2049/20048 and nolock, so rpcbind/lockd stay closed.
#
# Opt-in: myNas.ps4NetRoot.enable defaults to false, so a NAS built without it
# has no export line, no firewall rule, no WebKitty fetch and no unit.
let
  interface = "enp1s0";
  inherit (lan) nas ps4Linux;
  inherit (import ../../lib/ps4-netroot.nix) rootPath;

  # The page that loads GoldHEN from the PS4 browser at every relaunch.
  # Pinned to the revision used for the first successful boot; served as
  # static files exactly as cloned.
  webkitty = pkgs.fetchFromGitHub {
    owner = "ArabPixel";
    repo = "WebKitty";
    rev = "21b24736b22f926310776c2e1880b790f5716799";
    hash = "sha256-stFMO7UD+BSxTWsoiLIqf1OaemAQywgWTIUdvs67ZAw=";
  };
in
{
  options.myNas.ps4NetRoot.enable = lib.mkEnableOption "the original-2013 PS4 NFSv3 root export, its firewall rules and the GoldHEN page";

  config = lib.mkIf config.myNas.ps4NetRoot.enable {
    # NFSv3 for the kernel's own nfsroot client. fsid=74 is the value the
    # running console mounted with; changing it would stale its root handle.
    # no_root_squash: this is the console's whole root filesystem.
    services.nfs.server.exports = ''
      ${rootPath} ${ps4Linux}(rw,sync,no_subtree_check,no_root_squash,fsid=74)
    '';

    networking.firewall.extraInputRules = ''
      iifname "${interface}" ip saddr ${ps4Linux} ip daddr ${nas} tcp dport { 2049, 20048 } accept comment "PS4 NixOS NFSv3 root"
      iifname "${interface}" ip saddr ${lan.subnet} ip daddr ${nas} tcp dport 8000 accept comment "PS4 GoldHEN page (WebKitty)"
    '';

    systemd.services.ps4-goldhen-page = {
      description = "WebKitty GoldHEN page for PS4 relaunches (LAN only)";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      serviceConfig = {
        # Bound to the LAN address only. NetworkManager can report online
        # before the static address exists (see storage.nix), so keep
        # retrying instead of failing once at boot.
        ExecStart = "${lib.getExe pkgs.python3} -I -m http.server 8000 --bind ${nas} --directory ${webkitty}";
        Restart = "always";
        RestartSec = 5;
        DynamicUser = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        NoNewPrivileges = true;
        RestrictAddressFamilies = [ "AF_INET" ];
        CapabilityBoundingSet = "";
      };
    };
  };
}
