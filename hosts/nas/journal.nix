{
  config,
  lib,
  lan,
  ...
}:
# Fleet journald substrate, receiver side (issue #135, workstream 1). The NAS
# holds the fleet's remote journal on the NVMe pool (@fast/journal-remote,
# bound at /var/log/journal/remote — journal-remote's default output). SplitMode = "host"
# below keeps each sender in its own file set, so the strix and the worker
# (admitted since 2026-08-21, #229) never interleave. Continuous
# writeback is why this lives on the SSD: it would be wear on the eMMC and
# spin-up poison for the HDD. The weekly NVMe→HDD archive job and its
# liveness dead-man's switch are deliberately NOT here — they depend on the
# HDD and land with it.
#
# Ungated by design: the substrate is not user-facing, costs nothing while
# idle, and has no device-ID dependency beyond the pool ./home-disk.nix asserts.
{
  # /mnt/fast is the 1TB pool's @fast since the 2026-10-25 home cutover
  # (./home-disk.nix); journal-remote keeps its default output path via this
  # bind. systemd's fstab generator orders the bind after mnt-fast.mount on its own.
  fileSystems."/var/log/journal/remote" = {
    device = "/mnt/fast/journal-remote";
    fsType = "none";
    options = [
      "bind"
      "nofail"
    ];
  };

  # The local system journal has no size cap. Tom, 2026-11-10: "there should
  # be no size cap on journal or other such crucial directories. otherwise we
  # lost information." journald's implicit limits are 10% of the filesystem
  # with a 4G ceiling, and at most 100 archived files. On the 57G eMMC root
  # the 4G ceiling was reached by 2026-11-08 ("System Journal ... is 3.9G, max
  # 3.9G, 0B free"), and journald had begun deleting the oldest entries: the
  # earliest line left on 2026-11-10 is from 2026-08-26. journald accepts no
  # "infinity", so both limits are set beyond any disk in the fleet.
  #
  # The one bound left is journald's SystemKeepFree default, the smaller of 15%
  # of the filesystem and 4G. It vacuums only when the disk would otherwise
  # fill. The storage alerts (./storage-alerts.nix) fire long before that: the
  # eMMC root at 75%. At the measured ~50MB/day the eMMC holds years of
  # journal, and after the /var move (./system-off-emmc.nix) the 1TB pool
  # holds it. Raising a limit deletes nothing on a switch.
  services.journald.settings.Journal = {
    SystemMaxUse = "16T";
    SystemMaxFiles = 1000000;
  };

  services.journald.remote = {
    enable = true;
    # The 26.11 receiver uses HTTP on the systemd socket. The firewall
    # below continues to restrict uploads to the named LAN senders.
    settings.Remote = {
      # No size cap, for the same reason as the local journal above (Tom,
      # 2026-11-10). This was 100G, with journal-remote's default of at most
      # 100 archived files; 48 files were in use on 2026-11-10 (41 from the
      # strix). Both are now set beyond any disk. journal-remote's KeepFree
      # default still keeps the 1TB pool from filling, and the pool alert
      # fires first. Rotated files move to the HDD by hand (journal-archive,
      # ../../modules/journal-upload.nix).
      MaxUse = "16T";
      MaxFiles = 1000000;
      SplitMode = "host";
    };
  };

  # Only stationary compute hosts may upload. The Zenbook roams between networks.
  networking.firewall.extraInputRules =
    lib.optionalString (config.myFleet.active "strix-worker") ''
      ip saddr ${lan.strix-worker} tcp dport 19532 accept comment "journald-remote upload from strix-worker"
    ''
    + ''
      ip saddr ${lan.strix-coordinator} tcp dport 19532 accept comment "journald-remote upload from strix (LAN; /30 retired 2026-08-21)"
    '';
}
