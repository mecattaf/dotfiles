{ lib, ... }:
let
  registry = import ../modules/mesh-registry.nix;
  targets = {
    strix-coordinator = "strix-coordinator";
    strix-worker = "strix-worker";
    strix = "strix-coordinator"; # temporary compatibility alias
    nas = "nas";
    client = "client";
  };
  # Friends' Macs: `ssh marwan-mac`, `ssh frank-mac`. Host keys are pinned
  # system-wide by modules/mesh.nix from the same file.
  macs = import ../modules/managed-macs.nix;
in
assert builtins.all (name: builtins.hasAttr name registry) (builtins.attrValues targets);
{
  programs.ssh = {
    enable = true;
    enableDefaultConfig = false;
    settings =
      lib.mapAttrs (_: target: {
        HostName = target;
        User = "tom";
        AddressFamily = "inet";
        BatchMode = true;
        PasswordAuthentication = false;
        KbdInteractiveAuthentication = false;
        IdentityAgent = "none";
        ForwardAgent = false;
        UserKnownHostsFile = "/etc/ssh/ssh_known_hosts";
        ConnectTimeout = 10;
        ConnectionAttempts = 1;
        ServerAliveInterval = 15;
        ServerAliveCountMax = 3;
        IdentityFile = "~/.ssh/id_ed25519";
        IdentitiesOnly = true;
        StrictHostKeyChecking = "yes";
      }) targets
      // lib.mapAttrs' (
        name: m:
        lib.nameValuePair "${name}-mac" {
          HostName = builtins.head m.aliases;
          User = m.user;
          IdentityFile = "~/.ssh/id_ed25519";
          IdentitiesOnly = true;
          StrictHostKeyChecking = "yes";
        }
      ) macs;
  };
}
