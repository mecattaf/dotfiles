# Imagine Music PoC (2026-12-11 note): a web player and a read-only Subsonic
# allowlist under http://music.internal/imagine. The browser holds no
# credentials; Caddy injects them from the agenix secret at request time.
# Only ping, getPlaylists, getPlaylist, getCoverArt and stream are proxied, GET
# and HEAD only, and only for LAN and loopback sources (unauthenticated read).
# reverse_proxy is excluded from the default log: it logs the rewritten
# upstream URI, password included. Activation is left to the fleet-update
# protocol; staging runs the same routes from imagine-music-wf/stage.
{ config, ... }:
{
  # Merges with front-door.nix's reverse_proxy; `route` orders before it.
  services.caddy.virtualHosts."http://music.internal".extraConfig = ''
    import ${./imagine-music-wf/routes.caddy} ${./imagine-music-wf/player}
  '';

  # Native option: becomes the unit's EnvironmentFile, read by PID 1.
  services.caddy.environmentFile = config.age.secrets.navidrome-credentials.path;

  # Caddy's reverse_proxy logs the rewritten URI (p=<password>) on aborted streams.
  services.caddy.logFormat = ''
    level ERROR
    exclude http.handlers.reverse_proxy
  '';
}
