{ config, lib, ... }:
{
  # Public certificate only. The private CA stays in Caddy's state on the NAS.
  security.pki.certificateFiles = lib.mkIf (config.networking.hostName == "client") [
    ../certs/browser-root.crt
  ];
}
