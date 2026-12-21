{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.myNas.homeDisk;
  pool = "${cfg.device}-part1";
  migrate = pkgs.callPackage ../../pkgs/nas-home-migrate {
    expectedDisk = cfg.device;
    expectedSerial = cfg.serial;
    expectedLabel = "nasprimary";
    expectedPartition = "1";
    expectedPartLabel = "disk-primary";
    hddUuid = config.myNas.storage.filesystemUuid;
    postgresql = config.services.postgresql.package;
  };
in
{
  options.myNas.homeDisk = {
    enable = lib.mkEnableOption "the manually prepared NAS home SSD (#599)";
    device = lib.mkOption {
      type = lib.types.str;
      default = "/dev/disk/by-id/nvme-WD_BLACK_SN7100_1TB_26051Y809195";
      description = "Whole-disk by-id identity of the shared Btrfs pool on partition 1.";
    };
    serial = lib.mkOption {
      type = lib.types.str;
      default = "26051Y809195";
      description = "Expected hardware serial of the home SSD.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion =
          lib.hasPrefix "/dev/disk/by-id/nvme-" cfg.device
          && lib.hasSuffix "_${cfg.serial}" cfg.device
          && cfg.serial != "";
        message = "NAS home disk: device must be a whole NVMe by-id path ending in the verified serial";
      }
    ];

    # Prepared manually only after the incoming serial is verified. A single
    # primary btrfs partition shares capacity between home and old fast state;
    # eMMC root/boot stays unchanged. The 256GB is Immich's since 2026-10-28
    # (./immich-disk.nix). The cutover kept the pre-cutover eMMC /home hidden
    # under this mount; reclaiming it is O1 phase 0 (20.9G on 2026-11-10).
    fileSystems."/home" = {
      device = pool;
      fsType = "btrfs";
      options = [
        "subvol=@home"
        "compress=zstd:1"
        "noatime"
        "nofail"
        "x-systemd.device-timeout=10s"
      ];
    };
    fileSystems."/mnt/home-snapshots" = {
      device = pool;
      fsType = "btrfs";
      options = [
        "subvol=@snapshots"
        "noatime"
        "nofail"
        "x-systemd.device-timeout=10s"
      ];
    };

    fileSystems."/mnt/fast" = {
      device = pool;
      fsType = "btrfs";
      # Preserve the booted option order. mkForce requires an explicit initrd mount.
      options = lib.mkForce [
        "subvol=@fast"
        "compress=zstd:1"
        "noatime"
        "x-initrd.mount"
      ];
      neededForBoot = true;
    };

    # Refuse a second agent home on eMMC. In shared mode the same SSD is
    # additionally boot-critical through @fast/nix (live since the 2026-10-25
    # cutover).
    # user@1000 is an instance of systemd's user@.service: asDropinIfExists only
    # matches exact upstream names, so it wrote a full user@1000.service with no
    # ExecStart and the user manager never started (2026-10-25 gen 87 boot).
    systemd.services."user@1000" = {
      overrideStrategy = "asDropin";
      unitConfig.RequiresMountsFor = [ "/home" ];
    };

    # Export the SAME helper that is installed, including the server-matched
    # pg_dumpall. Copy its closure to the installer for bench preparation.
    system.build.nas-home-migrate = migrate;
    environment.systemPackages = [ migrate ];
  };
}
