{
  pkgs,
  lib,
  self,
}:
let
  registry = import ../../modules/mesh-registry.nix;
  configs = lib.mapAttrs (_: host: host.config) self.nixosConfigurations;
  inherit (configs) nas;
  compute = lib.filterAttrs (_: cfg: lib.elem "compute" cfg.myFleet.roles) configs;
  # The NAS admits a compute host only while its registry row is in service.
  active = lib.filterAttrs (name: _: nas.myFleet.active name) compute;
  dormant = lib.filterAttrs (name: _: !(nas.myFleet.active name) && addressOf name != null) configs;
  addressOf = name: registry.${name}.address;

  # "/path client(options) client(options)", one export per line.
  exports = map (
    line:
    let
      words = lib.filter (word: word != "") (lib.splitString " " line);
    in
    {
      path = lib.head words;
      clients = map (
        word:
        let
          parts = builtins.match "([^(]+)\\((.*)\\)" word;
        in
        {
          address = lib.elemAt parts 0;
          options = lib.splitString "," (lib.elemAt parts 1);
        }
      ) (lib.tail words);
    }
  ) (lib.filter (line: line != "") (lib.splitString "\n" nas.services.nfs.server.exports));
  allClients = lib.concatMap (export: export.clients) exports;
  isExportedTo =
    address: path:
    lib.any (
      export: export.path == path && lib.any (client: client.address == address) export.clients
    ) exports;
  # The NAS paths a host mounts; NFSv4 paths are relative to /mnt/nas.
  mountedFromNas =
    cfg:
    map (fs: lib.removeSuffix "/" "/mnt/nas${lib.removePrefix "nas:" fs.device}") (
      lib.filter (fs: lib.hasPrefix "nas:" (toString fs.device)) (lib.attrValues cfg.fileSystems)
    );
in
assert active != { };
# No compute host holds an operator secret.
assert lib.all (
  cfg:
  !cfg.mySecrets.enable
  && lib.all (name: name == "gufo-tp2-control-token") (lib.attrNames cfg.age.secrets)
) (lib.attrValues compute);
# Agent skills are managed outside dotfiles (Tom, 2026-12-08): a file declared
# at or under a skill root would take the writable root over.
assert lib.all (
  cfg:
  let
    skillRoots = [
      ".claude/skills"
      ".claude-work/skills"
      ".agents/skills"
      ".codex/skills"
    ];
    inRoot = target: lib.any (root: target == root || lib.hasPrefix "${root}/" target) skillRoots;
  in
  !(lib.any (file: file.enable && inRoot file.target) (
    lib.attrValues cfg.home-manager.users.tom.home.file
  ))
) (lib.attrValues configs);

# NFS admits compute hosts in service and nobody else, never as root, and only
# documents is writable.
assert exports != [ ];
assert lib.all (client: lib.elem client.address (map addressOf (lib.attrNames active))) allClients;
assert lib.all (
  client: lib.elem "root_squash" client.options && !(lib.elem "no_root_squash" client.options)
) allClients;
assert lib.all (
  export:
  export.path == "/mnt/nas/documents"
  || lib.all (client: lib.elem "ro" client.options && !(lib.elem "rw" client.options)) export.clients
) exports;
# Operator state must not cross a Btrfs export boundary.
assert lib.all (
  export:
  !(lib.any (private: export.path == private || lib.hasPrefix "${private}/" export.path) [
    "/mnt/nas/services"
    "/mnt/nas/backups"
    "/mnt/nas/.snapshots"
  ])
) exports;
# What a host in service mounts from the NAS is exported to it.
assert lib.all (name: lib.all (isExportedTo (addressOf name)) (mountedFromNas active.${name})) (
  lib.attrNames active
);
# The NAS firewall opens nothing for a dormant host.
assert lib.all (
  name: !(lib.hasInfix "saddr ${addressOf name} " nas.networking.firewall.extraInputRules)
) (lib.attrNames dormant);
pkgs.runCommand "fleet-roles" { } ''touch "$out"''
