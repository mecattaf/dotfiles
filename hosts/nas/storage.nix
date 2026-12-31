{
  config,
  lib,
  pkgs,
  lan,
  ...
}:
let
  cfg = config.myNas.storage;
  # Keep the same absolute root the strix used for Immich and Navidrome.
  # Their databases contain media paths, so preserving /mnt/nas makes the
  # restore a data move rather than an in-database path rewrite.
  storageRoot = "/mnt/nas";
  workerActive = config.myFleet.active "strix-worker";
  worker = opts: lib.optionalString workerActive " ${lan.strix-worker}(${opts})";

  # smartd's default notifier only writes to `wall`, which nobody reads here
  # (#924). This writes a failure marker instead, under the reconciler's lock.
  # Its first line starts with a date, never "<unit> failed", so the reconciler
  # leaves it alone. smartd limits the repeats itself.
  smartMarker = pkgs.writeShellScript "smart-marker" ''
    set -eu
    export PATH=${
      lib.makeBinPath [
        pkgs.coreutils
        pkgs.util-linux
      ]
    }
    dir=${lib.escapeShellArg config.myFailureSurfacing.markerDir}
    install -d -m 0755 "$dir"
    exec 9>"$dir/.failure-marker-reconcile.lock"
    flock 9
    marker="$dir/smart-$(basename "$SMARTD_DEVICE")"
    printf '%s  %s\n  check: sudo smartctl -a %s; journalctl -u smartd\n' \
      "$(date '+%Y-%m-%d %H:%M')" "$SMARTD_MESSAGE" "$SMARTD_DEVICE" > "$marker"
    chmod 0644 "$marker"
  '';
in
{
  options.myNas.storage = {
    enable = lib.mkEnableOption "the verified NAS data disk and its NFS export";
    filesystemUuid = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Verified Btrfs filesystem UUID of the NAS data disk";
    };
    smartDevice = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/dev/disk/by-id/ata-...";
      description = "Verified stable by-id path for SMART monitoring";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.filesystemUuid != null;
        message = "myNas.storage.filesystemUuid must be recorded from the real HDD before enabling storage";
      }
      {
        assertion = cfg.smartDevice != null;
        message = "myNas.storage.smartDevice must be a verified /dev/disk/by-id path before enabling storage";
      }
    ];

    fileSystems.${storageRoot} = {
      device = "/dev/disk/by-uuid/${cfg.filesystemUuid}";
      fsType = "btrfs";
      options = [
        "noatime"
        "compress=zstd:3"
        "nofail"
        "x-systemd.device-timeout=10s"
      ];
    };

    services.btrfs.autoScrub = {
      enable = true;
      # /mnt/fast is the 1TB pool: one filesystem under /home, /var and /nix (#925).
      fileSystems = [
        storageRoot
        "/mnt/fast"
      ];
      interval = "monthly";
    };

    services.smartd = {
      enable = true;
      autodetect = false;
      devices = [
        {
          device = cfg.smartDevice;
          options = "-a -n standby,q -W 4,45,50 -M exec ${smartMarker}";
        }
        {
          device = "/dev/disk/by-id/nvme-Fanxiang_S500Pro_256GB_26040259615000015";
          options = "-a -M exec ${smartMarker}";
        }
      ]
      ++ lib.optionals config.myNas.homeDisk.enable [
        {
          device = config.myNas.homeDisk.device;
          options = "-a -M exec ${smartMarker}";
        }
      ];
    };

    # ── hd-idle: spin the HDD down after 20 min idle (F2-4) ──────────────────
    # smartd above (D50) only watches health and is deliberately `-n
    # standby,q` so its own polling never wakes the disk — it does not spin
    # anything down by itself. hd-idle is the thing that issues the actual
    # spindown command. Upstream (adelolmo/hd-idle) warns it is "not
    # compatible with the usage of disk monitoring tools like smartmontools";
    # in practice the two have coexisted here because smartd's `standby,q`
    # mode checks power state first and skips the test instead of forcing a
    # spin-up — if F2-6's 48h acceptance check ever shows the start/stop
    # count climbing, suspect this interaction first.
    #
    # `-i 0` sets the default idle timeout to 0 (never spin down) for every
    # disk hd-idle can see, then the `-a <device> -i 1200` pair overrides
    # that for this HDD only (1200s = 20min). The NAS nix store and
    # everything else on this box live on NVMe and must never be told to
    # spin down. Do NOT use `hdparm -S`: WD Red firmware is known to ignore
    # it (sheet F2-4).
    #
    # The k3s volumes that used to keep this disk awake moved to the NVMe on
    # 2026-09-30, and ax and k3s were retired from the fleet on 2026-10-13.
    systemd.services.hd-idle = {
      description = "Spin down the NAS HDD after 20 min idle (F2-4)";
      wantedBy = [ "multi-user.target" ];
      after = [ "local-fs.target" ];
      serviceConfig = {
        Type = "simple";
        ExecStart = "${lib.getExe pkgs.hd-idle} -i 0 -a ${cfg.smartDevice} -i 1200";
        Restart = "on-failure";
        RestartSec = "10s";
      };
    };

    # Give each exported subvolume its own fsid. Clients mount the top level, and
    # nfsd walks from there into any subvolume, so what they must not read is
    # closed by directory mode in the tmpfiles rules below, not by this list.
    # Photos and videos live on an external drive since 2026-12-18 (#923).
    # The wildcard listener avoids racing NetworkManager. Scope access in nftables below.
    services.nfs.server = {
      enable = true;
      exports =
        let
          coordinator = opts: "${lan.strix-coordinator}(${opts})";
        in
        ''
          ${storageRoot} ${coordinator "ro,sync,fsid=0,no_subtree_check,root_squash"}${worker "ro,sync,fsid=0,no_subtree_check,root_squash"}
          ${storageRoot}/music ${coordinator "ro,sync,fsid=2,no_subtree_check,root_squash"}
          ${storageRoot}/documents ${coordinator "rw,sync,fsid=3,no_subtree_check,root_squash"}${worker "ro,sync,fsid=3,no_subtree_check,root_squash"}
        '';
    };
    networking.firewall.extraInputRules =
      lib.optionalString workerActive ''
        ip saddr ${lan.strix-worker} tcp dport 2049 accept comment "NFSv4 from strix-worker"
      ''
      + ''
        ip saddr ${lan.strix-coordinator} tcp dport 2049 accept comment "NFSv4 from strix (LAN; /30 retired 2026-08-21)"
      '';

    # With the wildcard bind the address race is gone, but nfsd must still not
    # start before the exported tree is mounted — exporting the bare mountpoint
    # directory would hand clients an empty fsid=0 root. network-online stays
    # as ordering hygiene only; it is NOT sufficient for address availability
    # (see the hostName retirement above) and nothing here depends on it being.
    systemd.services.nfs-server = {
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      unitConfig.RequiresMountsFor = [ storageRoot ];
    };

    # 'z' (adjust-only), deliberately not 'd': if a runbook step were skipped,
    # 'd' would silently create plain DIRECTORIES where subvolumes belong and
    # the data migration would land unsnapshottable. 'z' only enforces
    # ownership/mode on what the runbook created.
    systemd.tmpfiles.rules = [
      "z ${storageRoot}/music 0750 tom users -"
      "z ${storageRoot}/photos 0700 tom users -"
      "z ${storageRoot}/documents 0750 tom users -"
      "z ${storageRoot}/videos 0750 tom users -"
      "z ${storageRoot}/services 0711 root root -"
      # Root only, so root_squash keeps NFS clients out: the backup snapshots
      # and the 2026-11-26 copy of the notes (#927). The live notes are in /home.
      "z ${storageRoot}/.backup-snapshots 0700 root root -"
      "z ${storageRoot}/notes 0700 root root -"
      # No communications root here: the mail blobs moved to the SSD on
      # 2026-12-09 (home/communications.nix).
    ];
  };
}
