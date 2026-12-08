{
  config,
  lib,
  ...
}:
let
  communications = config.home-manager.users.tom.services.communications;
in
{
  imports = [
    ../../modules/agent-offload.nix
  ];

  # Communications (home/communications.nix) listens on the tailnet address
  # only. Open its port on tailscale0 so the rest of the tailnet reaches it;
  # the input policy still drops it on every other interface.
  networking.firewall.interfaces.tailscale0.allowedTCPPorts =
    lib.optional communications.enable communications.port;

  # The router must stay reachable when an agent exhausts memory. Reserve
  # memory through the parent slice as well as at each essential service.
  systemd.slices.system.sliceConfig.MemoryMin = "512M";
  # NixOS uses Accept=yes SSH here, so protect the actual per-connection
  # template and its implicit parent slice, rather than an unused sshd unit.
  systemd.slices.system-sshd.sliceConfig.MemoryMin = "64M";
  systemd.services =
    lib.genAttrs [ "dnsmasq" "adguardhome" "tailscaled" "sshd@" ] (name: {
      serviceConfig = {
        OOMScoreAdjust = -900;
        MemoryAccounting = true;
        MemoryMin =
          if name == "adguardhome" then
            "128M"
          else if name == "sshd@" then
            "32M"
          else
            "64M";
      };
    })
    // {
      # A user-owned ManagedOOMPreference can be ignored by the system oomd
      # when it selects descendants of a root-owned ancestor. Protect the
      # root-owned manager too; kernel OOM still selects individual processes.
      "user@" = {
        overrideStrategy = "asDropin";
        serviceConfig.ManagedOOMPreference = "omit";
      };
    };
}
