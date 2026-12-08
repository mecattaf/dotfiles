{ config, lib, ... }:
let
  cfg = config.myPs4.networkRoot;
in
{
  options.myPs4.networkRoot = {
    enable = lib.mkEnableOption "an explicit, per-console NFSv3 root";
    server = lib.mkOption {
      type = lib.types.str;
      default = "";
    };
    exportPath = lib.mkOption {
      type = lib.types.str;
      default = "";
    };
    address = lib.mkOption {
      type = lib.types.str;
      default = "";
      description = "Static client IPv4 address with prefix, outside the DHCP pool.";
    };
    gateway = lib.mkOption {
      type = lib.types.str;
      default = "";
    };
    interface = lib.mkOption {
      type = lib.types.str;
      default = "eth0";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = builtins.match "[0-9.]+" cfg.server != null && cfg.server != "";
        message = "PS4 network root needs an explicit IPv4 server.";
      }
      {
        assertion = builtins.match "/[A-Za-z0-9/_.-]+" cfg.exportPath != null;
        message = "PS4 network root needs an explicit absolute export path without whitespace.";
      }
      {
        assertion = builtins.match "[0-9.]+/[0-9]+" cfg.address != null && cfg.gateway != "";
        message = "PS4 network root needs an explicit static client address/prefix and gateway.";
      }
      {
        assertion = builtins.match "[A-Za-z0-9_.-]+" cfg.interface != null;
        message = "PS4 network root needs an explicit interface name.";
      }
    ];

    # Stage 1 configures this interface. Never bounce the interface carrying
    # the mounted root while starting NetworkManager in stage 2.
    networking.usePredictableInterfaceNames = false;
    networking.networkmanager.enable = lib.mkDefault true;
    networking.networkmanager.unmanaged = [ "interface-name:${cfg.interface}" ];
    networking.networkmanager.ensureProfiles.profiles = lib.mkForce { };
    # Keep the fleet's native systemd-resolved integration. It can use the
    # global NAS DNS server even though the root interface is unmanaged.
    networking.nameservers = lib.mkForce [ cfg.server ];

    fileSystems."/" = {
      device = "${cfg.server}:${cfg.exportPath}";
      fsType = "nfs";
      options = [
        "vers=3"
        "proto=tcp"
        "mountproto=tcp"
        "port=2049"
        "mountport=20048"
        "nolock"
        "hard"
        "noatime"
      ];
    };
  };
}
