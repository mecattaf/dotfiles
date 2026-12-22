# Stable NAS exports must match an installed derivation. Unit scripts are opaque.
{
  pkgs,
  lib,
  self,
}:
let
  system = pkgs.stdenv.hostPlatform.system;
  exported = self.packages.${system};
  hosts = lib.mapAttrs (
    _: configuration:
    let
      inherit (configuration) config;
      users = builtins.attrValues (config.home-manager.users or { });
      installed =
        config.environment.systemPackages
        ++ config.fonts.packages
        ++ lib.concatMap (user: user.home.packages) users;
      execStarts =
        services: section:
        lib.concatMap (service: lib.toList (service.${section}.ExecStart or [ ])) (
          builtins.attrValues services
        );
    in
    {
      inherit (configuration) pkgs;
      drvPaths = lib.catAttrs "drvPath" installed;
      units = builtins.unsafeDiscardStringContext (
        toString (
          execStarts config.systemd.services "serviceConfig"
          ++ execStarts config.systemd.user.services "serviceConfig"
          ++ lib.concatMap (user: execStarts user.systemd.user.services "Service") users
        )
      );
    }
  ) self.nixosConfigurations;
  # The host's own derivation for an exported name, or null. tryEval: the name
  # may also be a nixpkgs attribute that does not evaluate there (broken,
  # unsupported), and no host installs that one.
  hostDrvPath =
    host: name:
    let
      attempt = builtins.tryEval (host.pkgs.${name}.drvPath or null);
    in
    if attempt.success then attempt.value else null;
  installers =
    name:
    lib.filterAttrs (
      _: host:
      let
        drvPath = hostDrvPath host name;
      in
      drvPath != null
      && (
        builtins.elem drvPath host.drvPaths
        || lib.hasInfix (builtins.unsafeDiscardStringContext host.pkgs.${name}.outPath) host.units
      )
    ) hosts;
  mismatches = lib.concatMap (
    name:
    let
      owners = installers name;
      shipped = lib.mapAttrsToList (_: host: hostDrvPath host name) owners;
    in
    lib.optional (
      owners != { } && !(builtins.elem exported.${name}.drvPath shipped)
    ) "${name} (installed by ${lib.concatStringsSep ", " (builtins.attrNames owners)})"
  ) (builtins.attrNames exported);
in
assert lib.assertMsg (mismatches == [ ])
  "packages.${system} is not the derivation its host installs: ${lib.concatStringsSep "; " mismatches}";
pkgs.runCommand "packages-host-drv" { } ''
  touch $out
''
