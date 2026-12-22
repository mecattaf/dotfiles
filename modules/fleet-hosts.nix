{ config, lib, ... }:
let
  registry = import ./mesh-registry.nix;
  hosts = lib.filterAttrs (_: h: h.address != null) registry;
in
{
  networking.hosts =
    lib.mapAttrs' (_: h: lib.nameValuePair h.address h.names) hosts
    // lib.optionalAttrs (config.myFleet.has "compute") {
      "127.0.0.2" = lib.mkForce [ ];
    };
}
