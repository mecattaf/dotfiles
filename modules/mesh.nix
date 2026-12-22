{ lib, lan, ... }:
let
  registry = import ./mesh-registry.nix;
  macs = import ./managed-macs.nix;
  aliases =
    lib.concatMap (host: host.aliases) (lib.attrValues registry ++ lib.attrValues macs)
    ++ map (name: "${name}-mac") (lib.attrNames macs)
    ++ [
      lan.be550
      lan.printer
      lan.ps4Linux
    ];
  nonEmpty = s: s != "";

  # Operator keys that may also log in as tom (used to reach freshly-flashed hosts
  # from the controller during the flash campaign).
  operatorKeys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHuyYcI6TtVr2UBvyFXySczeRX+1tnaU3lJ8BdyVvw9s flasher@harness-20260427"
  ];

  meshKeys = lib.unique (
    lib.filter nonEmpty (lib.mapAttrsToList (_: h: h.userKey) registry) ++ operatorKeys
  );
in
{
  assertions = [
    {
      assertion = lib.allUnique (map lib.toLower aliases);
      message = "Each mesh name, alias and reserved LAN address must identify exactly one device.";
    }
  ];
  programs.ssh.knownHosts =
    lib.mapAttrs (_: h: {
      hostNames = h.aliases;
      publicKey = h.hostKey;
    }) (lib.filterAttrs (_: h: nonEmpty h.hostKey) registry)
    # A host's stage-1 sshd answers on its own port with its own key, so
    # `ssh -p 2222 root@nas` works without TOFU while the box is stuck in boot.
    // lib.mapAttrs' (
      name: h:
      lib.nameValuePair "${name}-initrd" {
        hostNames = map (a: "[${a}]:${toString h.initrd.port}") h.aliases;
        publicKey = h.initrd.hostKey;
      }
    ) (lib.filterAttrs (_: h: h ? initrd) registry)
    # Friends' Macs (./managed-macs.nix): pinned like fleet hosts, but outside
    # the fleet registry and never given tom's authorized keys from here.
    // lib.mapAttrs' (
      name: m:
      lib.nameValuePair "${name}-mac" {
        hostNames = m.aliases;
        publicKey = m.hostKey;
      }
    ) macs;

  users.users.tom.openssh.authorizedKeys.keys = meshKeys;

  # Root gets the same keys. On a headless key-only mesh, sudo is a single point
  # of failure (tom's account has no password); key-based root ssh is the recovery
  # path and what `nixos-rebuild --target-host root@…` drives. sshd's NixOS default
  # PermitRootLogin = "prohibit-password" keeps this key-only.
  users.users.root.openssh.authorizedKeys.keys = meshKeys;
}
