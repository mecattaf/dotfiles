{
  lib,
  pkgs,
  utils,
  ...
}:
# strix-coordinator keeps nothing but borrowed models and its own identity
# (Tom, 2026-12-31). `/` is a 4 GiB tmpfs; the disk is one btrfs (./disko.nix):
#
#   nix              /nix, garbage-collected at every boot
#   models           /var/lib/local-models, borrowed weights only
#   persist          /persist: host identity, logs and service state (`dirs`)
#   persist/scratch  /tmp, /var/tmp, /home, microVM state and coredumps;
#                    deleted and recreated at every boot
#
# Anything not named here starts empty at each boot. Between boots,
# strix-purge.service does the same work when the box is idle; it has no timer.
# `df -h /` shows the tmpfs; the disk is `df -h /nix`.
let
  persist = "/persist";
  scratch = "${persist}/scratch";
  bindFrom = source: {
    device = source;
    fsType = "none";
    options = [ "bind" ];
  };
  same = path: bindFrom "${persist}${path}";

  dirs = [
    "/var/log" # the journal
    "/var/lib/systemd" # linger, timer stamps, random seed
    "/var/lib/private" # DynamicUser state, llama-swap's usage history among it
    "/var/lib/tailscale" # the node identity
    "/var/lib/failure-markers"
    "/var/lib/tripwire"
  ];

  scratchDirs = {
    "/tmp" = "tmp";
    "/var/tmp" = "var-tmp";
    "/home" = "home";
    "/var/lib/microvms" = "microvms";
    "/var/lib/systemd/coredump" = "coredump";
  };
  scratchMounts = map (path: "${utils.escapeSystemdPath path}.mount") (lib.attrNames scratchDirs);
in
{
  fileSystems = {
    ${persist}.neededForBoot = true;
    "/nix".neededForBoot = true;
    # uid and gid allocations, read by the activation script in the initrd.
    "/var/lib/nixos" = same "/var/lib/nixos" // {
      neededForBoot = true;
    };
  }
  // lib.genAttrs dirs same
  // lib.mapAttrs (_: name: bindFrom "${scratch}/${name}") scratchDirs;

  # A failure is logged and the boot goes on with the old scratch. The
  # conditions keep a later start (every activation starts local-fs.target
  # again) from deleting a scratch that is in use.
  systemd.services.scratch-reset = {
    description = "Recreate the empty scratch subvolume";
    unitConfig = {
      DefaultDependencies = false;
      RequiresMountsFor = [ persist ];
      ConditionPathIsMountPoint = map (path: "!${path}") (lib.attrNames scratchDirs);
    };
    before = scratchMounts;
    wantedBy = scratchMounts;
    restartIfChanged = false;
    path = [
      pkgs.btrfs-progs
      pkgs.coreutils
    ];
    serviceConfig.Type = "oneshot";
    script = ''
      set +e
      if [ -e ${scratch} ]; then
        btrfs subvolume delete --recursive ${scratch} || echo "scratch-reset: the old scratch stays"
      fi
      [ -e ${scratch} ] || btrfs subvolume create ${scratch}
      install -d -m 1777 ${scratch}/tmp ${scratch}/var-tmp
      install -d -m 0755 ${scratch}/home ${scratch}/microvms ${scratch}/coredump
      exit 0
    '';
  };
  systemd.tmpfiles.rules = [ "d /home/tom 0700 tom users -" ];

  # Garbage collection once per boot, not on a timer. RemainAfterExit keeps an
  # activation, which starts multi-user.target again, from collecting closures
  # that were just built for the other hosts.
  nix.gc.automatic = lib.mkForce false;
  systemd.services.nix-gc = {
    wantedBy = [ "multi-user.target" ];
    serviceConfig.RemainAfterExit = true;
  };

  # Started by hand or by the NAS (`systemctl start strix-purge`), never here.
  systemd.services.strix-purge = {
    description = "Empty scratch and collect garbage if the box is idle";
    restartIfChanged = false;
    serviceConfig = {
      Type = "oneshot";
      ExecStart = lib.getExe (
        pkgs.writeShellApplication {
          name = "strix-purge";
          runtimeInputs = [
            pkgs.coreutils
            pkgs.findutils
            pkgs.procps
            pkgs.systemd
            pkgs.util-linux
          ];
          text = builtins.readFile ./strix-purge.sh;
        }
      );
    };
  };

  # Host identity read straight from /persist: no copy in /etc to go stale.
  environment.etc."machine-id".source = "${persist}/etc/machine-id";
  services.openssh.hostKeys = [
    {
      path = "${persist}/etc/ssh/ssh_host_ed25519_key";
      type = "ed25519";
    }
    {
      path = "${persist}/etc/ssh/ssh_host_rsa_key";
      type = "rsa";
      bits = 4096;
    }
  ];
  age.identityPaths = [
    "${persist}/etc/ssh/ssh_host_ed25519_key"
    "${persist}/etc/ssh/ssh_host_rsa_key"
  ];

  # A headless box whose root account is locked must not wait at an emergency
  # prompt nobody can open. A failure in the initrd (no /persist, no /nix)
  # panics and reboots after 30 s; if the entry was a one-shot, the default
  # generation then starts. A failed mount in stage 2 does not stop the boot,
  # so sshd (its keys are on /persist, mounted in the initrd) stays reachable.
  boot.kernelParams = [
    "boot.panic_on_fail"
    "panic=30"
  ];
  systemd.enableEmergencyMode = false;

  # /etc/shadow is rebuilt at every boot. tom's console password comes from a
  # root-only hash file written at install; ssh uses keys and sudo needs no
  # password, so a missing file locks the console password only.
  users.users.tom.hashedPasswordFile = "${persist}/etc/impermanence/tom.hash";
}
