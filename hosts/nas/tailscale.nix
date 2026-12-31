{ ... }:
{
  # The fleet's only exit node and subnet router. Reuse the already enrolled
  # nas-saas identity from the retired container, never run both daemons over it.
  # Keep /var/lib/tailscale and /var/lib/headscale intact for rollback.
  services.tailscale = {
    enable = true;
    # tailscaled derives its state directory from --state only when the parent
    # is named "tailscale"; without --statedir it has nowhere for Serve's TLS
    # certificates ("no TailscaleVarRoot") and Serve's HTTPS (the :8444
    # drain listener below) fails.
    extraDaemonFlags = [
      "--state=/var/lib/tailscale-personal/tailscaled.state"
      "--statedir=/var/lib/tailscale-personal"
    ];
    # Flags and routing features come from modules/fleet-transport.nix.
  };
  systemd.services.tailscaled = {
    unitConfig.ConditionPathExists = "/var/lib/tailscale-personal/tailscaled.state";
  };
  # Never reset Serve/Funnel here. Serve's handlers live only in tailscaled's
  # state and are set by hand. The one this repo asks Serve to keep is /drain/
  # on :8444, the academic drain's read-only master-index page. Everything else
  # `tailscale serve status` lists is a page an agent or Tom published by hand:
  # turn it off with `tailscale serve ... off` when its target is gone, and
  # never point one into /tmp (#951).
  # Bootstrap once (Serve --bg persists in the existing tailscaled state):
  #   tailscale serve --bg --https=8444 --set-path=/drain /var/lib/academic-drain-web
  # The existing checkpoint renderer writes just index.html here. No server,
  # generator timer, new agent harness or boot-time Serve reset is needed.
  systemd.tmpfiles.rules = [
    "d /var/lib/academic-drain-web 0700 tom users -"
  ];
  networking.firewall.interfaces.tailscale0 = {
    allowedTCPPorts = [
      22
      53
      2283
      4533
      32400
    ];
    allowedUDPPorts = [ 53 ];
  };
}
