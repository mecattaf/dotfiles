{
  config,
  lib,
  pkgs,
  lan,
  ...
}:
let
  cfg = config.myFleetTransport;
  host = config.networking.hostName;
  # Tailnet members (Tom, 2026-10-25: "default vanilla, make it work"). The
  # NAS is the only exit node and subnet router. The Zenbook (client) roams with
  # its own login. strix-coordinator keeps its own login as the independent
  # recovery box ("strix coordiantor having its own tailscale login allows us to
  # do the recovery process"). strix-worker is not on the tailnet at all
  # ("worker's tailnet login: fine, and i was thinking let's not"); it is
  # reached over the house LAN.
  supportedHosts = [
    "client"
    "nas"
    "strix-coordinator"
    "ps4-dummy"
  ];
  # A staged host is not yet a required online peer of the existing fleet.
  # Include itself while building its first-boot enrollment policy.
  hosts = lib.filter (name: config.myFleet.active name || name == host) supportedHosts;
  tailnetSuffix = "tail8dd1.ts.net";
  exitNode = "nas";
  # No host selects an exit node. The Zenbook's internet goes out through
  # whichever Wi-Fi it is on, so a dead NAS leaves the Freebox rung of the T-58
  # Wi-Fi ladder usable (D-55 "no-exit-client"); Tom can pick the NAS exit by
  # hand on the go. The coordinator reaches the internet directly through the
  # BE550, so it stays usable when the NAS is down.
  exitNodeClients = [ ];
  router = host == exitNode;
  # Only the roaming Zenbook needs the NAS subnet route (the house LAN through
  # the tailnet when it is away) and MagicDNS (nas.tail8dd1.ts.net, the Herdr
  # web UI's HTTPS name). Tailscale's defaults there; resolved keeps the Wi-Fi
  # DNS as the default route and sends only the tailnet domain to MagicDNS.
  # The coordinator is on the LAN and must not depend on the NAS route.
  roaming = host == "client";
  preferences = [
    "--hostname=${host}"
    "--accept-dns=${lib.boolToString roaming}"
    "--ssh=false"
  ]
  ++ (
    if router then
      [
        "--advertise-routes=${lan.subnet}"
        "--advertise-exit-node"
        "--accept-routes=false"
      ]
    else
      [
        "--accept-routes=${lib.boolToString roaming}"
        # An empty value clears any exit node a previous generation or a hand
        # `tailscale set` left in the persisted prefs.
        "--exit-node="
      ]
  );
  policy = pkgs.writeText "fleet-transport.json" (
    builtins.toJSON {
      inherit
        hosts
        tailnetSuffix
        exitNode
        exitNodeClients
        ;
      inherit (lan) subnet;
    }
  );
in
{
  options.myFleetTransport.enable = lib.mkOption {
    type = lib.types.bool;
    default = builtins.elem host supportedHosts;
    description = "Official Tailscale fleet membership (client, nas, strix-coordinator, ps4-dummy); NAS exit and LAN routing. Enrollment and key expiry are managed in the admin console.";
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = builtins.elem host supportedHosts && config.services.tailscale.enable;
        message = "Fleet transport requires an enabled Tailscale daemon on a supported tailnet host (client, nas, strix-coordinator, ps4-dummy); strix-worker stays off the tailnet (Tom, 2026-10-25).";
      }
      {
        assertion = config.services.tailscale.authKeyFile == null;
        message = "Fleet transport uses interactive enrollment and admin-console key expiry, without a delivered auth key.";
      }
      {
        assertion = !router || (config.myFleet.has "router" && config.myFleet.has "brain");
        message = "The NAS transport must retain both router and brain roles.";
      }
      {
        assertion = router || builtins.elem "--exit-node=" preferences;
        message = "Only the NAS is an exit node and no host selects one (D-55 no-exit-client; Tom, 2026-10-25 \"default vanilla, make it work\").";
      }
    ];
    services.tailscale = {
      enable = lib.mkDefault true;
      openFirewall = true;
      disableTaildrop = true;
      useRoutingFeatures = if router then "server" else "client";
      # Replace the previous fallback/client lists, including their stale flags.
      # No login-server means the official tailscale.com control plane.
      extraUpFlags = lib.mkForce preferences;
      extraSetFlags = lib.mkForce preferences;
    };
    # Native tailscaled-set orders these static preferences after tailscaled.
    # No flag selects a peer: clearing an exit node needs no NAS netmap, so a
    # missing NAS must not delay applying the recovery node's own preferences.
    environment.etc."fleet/transport.json".source = policy;
    environment.systemPackages = [
      (pkgs.writeShellApplication {
        name = "fleet-transport-check";
        runtimeInputs = [
          pkgs.python3
          pkgs.tailscale
        ];
        text = ''
          exec python3 ${../pkgs/fleet-transport/check.py} --policy ${policy} --host ${lib.escapeShellArg host} "$@"
        '';
      })
    ];
  };
}
