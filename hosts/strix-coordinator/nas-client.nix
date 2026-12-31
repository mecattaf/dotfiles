{
  config,
  lib,
  pkgs,
  lan,
  ...
}:
let
  cfg = config.myNasClient;
in
{
  options.myNasClient = {
    useRemoteStorage = lib.mkEnableOption "mounting the NAS NFS export at the historical /mnt/nas path";
  };

  config = lib.mkMerge [
    (lib.mkIf cfg.useRemoteStorage {
      boot.supportedFilesystems = [ "nfs" ];
      # soft/timeo/retrans are the load-bearing options: with the default hard
      # mount, a dead NAS makes every I/O on /mnt/nas retry FOREVER in the
      # kernel, and on 2026-08-02 that wedged PID 1 mid `nixos-rebuild switch`
      # long enough for the hardware watchdog (modules/strix.nix) to reset the
      # box. timeo=100 (10s/try, deciseconds) with retrans=3 returns EIO after
      # about 70s, well inside the 2m watchdog; the values date from the Wi-Fi
      # link and are only generous on the wire. No x-systemd.device-timeout:
      # 'nas:/' is not a device path, so systemd ignores it with a warning on
      # every generator run.
      fileSystems."/mnt/nas" = {
        device = "nas:/";
        fsType = "nfs4";
        options = [
          "noatime"
          "nofail"
          "noauto"
          "soft"
          "timeo=100"
          "retrans=3"
          "x-systemd.automount"
          "x-systemd.mount-timeout=30s"
          "x-systemd.idle-timeout=10min"
          "_netdev"
          # An early access can pull this lazy mount up before the NAS
          # answers (first seen 2026-08-29); network-online only says the local
          # link is up. Wait for the NAS itself:
          "x-systemd.requires=nas-reachable.service"
        ];
      };
      systemd.services.nas-reachable = {
        description = "Wait for the NAS NFS export to answer before mounting it";
        serviceConfig = {
          Type = "oneshot";
          # Stay active once passed: this gate exists for the boot race only,
          # so later automount triggers must not re-serialize behind a fresh
          # wait.
          RemainAfterExit = true;
          TimeoutStartSec = "3min";
          # After 120s proceed regardless: a genuinely dead NAS degrades to
          # the soft+nofail, lazy design above, never to a hung boot.
          ExecStart = pkgs.writeShellScript "wait-nas-reachable" ''
            for _ in $(${pkgs.coreutils}/bin/seq 120); do
              if ${pkgs.bash}/bin/bash -c 'exec 3<>/dev/tcp/nas/2049' 2>/dev/null; then
                exit 0
              fi
              ${pkgs.coreutils}/bin/sleep 1
            done
            echo "nas:2049 unreachable after 120s; letting mount.nfs4 try anyway" >&2
          '';
        };
      };

      # ── NFS readahead: undo the kernel's 128KB default (2026-08-29) ────────
      # Since kernel ~5.18 every NFS mount gets a 128KB bdi readahead window
      # regardless of rsize (it used to be 15x rsize = 15MB), which starves the
      # RPC pipeline on a sequential Library read. On the former Wi-Fi link
      # 16MB took one from 88 to 113 MB/s; the wired link (2.5 Gbit/s, 0.4 ms)
      # has not been measured. rsize/wsize already negotiate to 1MB (checked
      # live, do not add them).
      #
      # Hooked to the MOUNT UNIT, not boot: the bdi device is recreated with
      # the 128KB default on every automount trigger, so the setter must
      # re-fire each time the mount comes up.
      systemd.services.nfs-nas-readahead = {
        description = "Raise NFS readahead on /mnt/nas (the kernel default is 128KB)";
        wantedBy = [ "mnt-nas.mount" ];
        after = [ "mnt-nas.mount" ];
        serviceConfig.Type = "oneshot";
        # The findmnt guard: this unit is wanted by the mount JOB, which fires
        # it even when mount.nfs4 itself failed (seen on the 2026-08-29 boot
        # race) — and `mountpoint -d` then answers with the autofs trigger's
        # bdi, which has no read_ahead_kb. Nothing mounted → nothing to tune.
        script = ''
          ${pkgs.util-linux}/bin/findmnt --type nfs4 --mountpoint /mnt/nas >/dev/null || exit 0
          echo 16384 > "/sys/class/bdi/$(${pkgs.util-linux}/bin/mountpoint -d /mnt/nas)/read_ahead_kb"
        '';
      };
    })

    # ── NAS reachability tripwire (2026-08-21, "who watches the watcher") ──
    # The NAS is the house's router, DNS, cache, and archive; if it goes dark
    # the failure smells like "the internet is broken", not "the NAS died".
    # This box is the only other always-on host, and its internet route goes
    # through the BE550 rather than the NAS, so it carries the watch: a ping
    # probe every 5 minutes, a failure marker (shown at next interactive login) after
    # sustained silence. Marker-based like everything else — no paging.
    {
      myTripwire.nas-reachability = {
        description = "the NAS answers pings on its LAN address";
        intervalSeconds = 300;
        onBootSec = "5min";
        threshold = 1;
        comparison = "ge";
        # Sustained silence, not a single lost probe: ~15 min dark before
        # the marker fires (three consecutive failed 5-min probes).
        sustainSeconds = 900;
        # Re-arms when the value drops below this: a healthy probe says 0, so
        # rearm = 0 never re-armed (#937). Re-marks every 6 h while dark.
        rearm = 1;
        renotifySeconds = 21600;
        valueField = "NAS_DARK";
        sensorPath = [ pkgs.iputils ];
        sensor = ''
          if ping -c 2 -W 3 ${lan.nas} >/dev/null 2>&1; then
            echo "0 nas 1"
          else
            echo "1 nas 1"
          fi
        '';
        onFirePath = [ pkgs.coreutils ];
        onFire = ''
          mkdir -p /var/lib/failure-markers
          printf '%s — the NAS has not answered pings for ~15 min (episode %s)\n  the house router may be down: check TV-corner HDMI console, power, BE550\n' \
            "$(date '+%Y-%m-%d %H:%M')" "$4" \
            > /var/lib/failure-markers/nas-reachability
        '';
      };
    }
  ];
}
