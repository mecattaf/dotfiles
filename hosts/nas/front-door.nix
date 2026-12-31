{
  pkgs,
  lib,
  lan,
  ...
}:
# NAS front door for the plain-HTTP `.internal` sites. Caddy remains the
# media/browser/handwriting front door after private artifact hosting was
# retired on 2026-11-08; those vhosts are added here and by their host files.
#
# Bind: Tailscale Serve owns the NAS tailnet address (the academic drain's
# :8444 listener, hosts/nas/tailscale.nix), so Caddy must never bind a
# wildcard. default_bind keeps every site on the LAN address and loopback only.
#
# WireGuard supplies transport security on the tailnet; `.internal` names
# never resolve publicly.
{
  services.caddy = {
    enable = true;
    globalConfig = ''
      auto_https disable_redirects
      default_bind ${lan.nas} 127.0.0.1
    '';
  };

  # Boot guard (#744). On the 8 Nov boot Caddy started before 10.42.0.1 was
  # on enp1s0, failed `bind: cannot assign requested address`, and stayed
  # down: the module's RestartPreventExitStatus=1 makes that exit terminal,
  # so restart-on-failure never retried. Wait for the address, bounded at
  # 30 s, so a real fault still fails the unit. Same shape as AdGuard's
  # wait-adguard-lan (modules/adguardhome.nix).
  systemd.services.caddy = {
    after = [ "NetworkManager-ensure-profiles.service" ];
    wants = [ "NetworkManager-ensure-profiles.service" ];
    serviceConfig.ExecStartPre = [
      (pkgs.writeShellScript "wait-caddy-lan" ''
        for _ in $(${pkgs.coreutils}/bin/seq 30); do
          if ${pkgs.iproute2}/bin/ip -4 addr show dev enp1s0 | ${pkgs.gnugrep}/bin/grep -q '${lib.escapeRegex lan.nas}/'; then
            exit 0
          fi
          ${pkgs.coreutils}/bin/sleep 1
        done
        echo "NAS LAN address ${lan.nas} not on enp1s0 after 30 s" >&2
        exit 1
      '')
    ];
  };

  # Memorable intranet names for the media services the NAS runs itself
  # (hosts/nas/media.nix). AdGuard answers 10.42.0.1 for each of them
  # (modules/adguardhome.nix); the port URLs stay available beside them.
  services.caddy.virtualHosts = {
    # The photos and videos moved to an external drive on 2026-12-18, and Immich
    # and Plex are stopped (hosts/nas/media.nix, #923). When they are thawed,
    # photos goes back to `reverse_proxy 127.0.0.1:2283`, and videos to
    # `redir / /web/ 302` (Plex answers 401 on its bare root) with
    # `reverse_proxy 127.0.0.1:32400`.
    "http://photos.internal".extraConfig = ''
      respond "Immich is stopped until the photo files return" 503
    '';
    "http://music.internal".extraConfig = ''
      reverse_proxy 127.0.0.1:4533
    '';
    "http://videos.internal".extraConfig = ''
      respond "Plex is stopped until the video files return" 503
    '';
  };

  # LAN clients reach Caddy on the router address. Tailnet clients retain :80
  # for internal sites. The tailnet :443 closed with herdr-web-ui (Herdr v1
  # removal); nothing listens there now.
  networking.firewall.extraInputRules = ''
    iifname "enp1s0" ip saddr ${lan.subnet} tcp dport { 80, 443 } accept comment "Caddy front door (LAN)"
  '';
  networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 80 ];
}
