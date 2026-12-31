{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.handwriting-annotation;
  package = pkgs.callPackage ../pkgs/handwriting-annotation { };
  intakePackage = pkgs.callPackage ../pkgs/handwriting-intake { };
in
{
  options.services.handwriting-annotation.enable = lib.mkEnableOption "private handwriting annotation";
  config = lib.mkIf cfg.enable {
    environment.systemPackages = [
      package
      intakePackage
    ];
    systemd.tmpfiles.rules = [ "d /var/lib/handwriting-intake 0700 tom users -" ];
    # The NAS front door (hosts/nas/front-door.nix) owns ingress and DNS.
    services.caddy.enable = true;
    systemd.services.handwriting-annotation = {
      description = "Writer-confirmed handwriting annotation";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      # Import once explicitly. Updating/restarting the app never seeds, replaces,
      # or truncates tasks, the append-only review log, or evidence snapshots.
      unitConfig.ConditionPathExists = "/var/lib/handwriting-annotation/tasks.json";
      serviceConfig = {
        User = "tom";
        Group = "users";
        StateDirectory = "handwriting-annotation";
        StateDirectoryMode = "0700";
        WorkingDirectory = "/var/lib/handwriting-annotation";
        ExecStart = "${package}/bin/handwriting-annotation --state /var/lib/handwriting-annotation serve --port 8766 --trusted-origin https://handwriting.internal";
        Restart = "on-failure";
        RestartSec = 2;
        UMask = "0077";
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        ReadWritePaths = [ "/var/lib/handwriting-annotation" ];
        # It runs as tom, who owns the decrypted secrets, and reads none (#960).
        InaccessiblePaths = [ "/run/agenix.d" ];
      };
    };
    # ── backups: hand-run, no timers (Tom, 2026-09-30, ruling D17) ──────────
    # No scheduled agent work is declared in dotfiles, so the two daily
    # snapshot timers are gone; both services stay and are run by hand (any
    # schedule would be an agency scheduled item, never a dotfiles timer):
    #   sudo systemctl start handwriting-annotation-backup handwriting-intake-backup
    # The two functions Tom wants preserved through that move:
    #   (A) his own corrections made via handwriting.internal are saved and
    #       feed back, so the recogniser keeps improving from them;
    #   (B) the written contents of each capture become a Markdown file in
    #       ~/today that he references during the day.
    #
    # Application-consistent export into the existing NAS documents tier.
    # SQLite's online backup API is used by the app, never a copy of live WAL.
    systemd.services.handwriting-annotation-backup = {
      description = "Snapshot handwriting annotations onto the NAS documents tier";
      unitConfig = {
        ConditionPathExists = "/var/lib/handwriting-annotation/tasks.json";
        RequiresMountsFor = [ "/mnt/nas/documents" ];
      };
      serviceConfig = {
        Type = "oneshot";
        User = "tom";
        Group = "users";
        UMask = "0077";
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        ReadWritePaths = [
          "/var/lib/handwriting-annotation"
          "/mnt/nas/documents"
        ];
        ExecStart = pkgs.writeShellScript "handwriting-annotation-backup" ''
          set -eu
          # Trigger the automount, then refuse an unmounted lookalike: the target must be
          # /mnt/nas or below (NFS on a client, the local btrfs data disk on the NAS).
          cd /mnt/nas/documents
          target=$(${pkgs.util-linux}/bin/findmnt -n -o TARGET -t nfs,nfs4,btrfs --target "$PWD")
          case "$target" in
            /mnt/nas | /mnt/nas/*) ;;
            *) echo "refusing: $PWD is not on the NAS data tier" >&2; exit 1 ;;
          esac
          destination="$PWD/handwriting-annotation-backups"
          ${pkgs.coreutils}/bin/mkdir -p "$destination"
          stamp=$(${pkgs.coreutils}/bin/date -u +%Y%m%dT%H%M%S.%NZ)
          exec ${package}/bin/handwriting-annotation \
            --state /var/lib/handwriting-annotation snapshot --output "$destination/$stamp"
        '';
      };
    };
    # Manual one-capture pilot: installing the CLI does not scan or OCR the inbox.
    # Its independent source/request/export evidence joins the same NAS tier.
    systemd.services.handwriting-intake-backup = {
      description = "Snapshot Huion intake evidence onto the NAS documents tier";
      unitConfig = {
        ConditionPathExists = "/var/lib/handwriting-intake/intake.sqlite3";
        RequiresMountsFor = [ "/mnt/nas/documents" ];
      };
      serviceConfig = {
        Type = "oneshot";
        User = "tom";
        Group = "users";
        UMask = "0077";
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        ReadWritePaths = [
          "/var/lib/handwriting-intake"
          "/mnt/nas/documents"
        ];
        Restart = "on-failure";
        RestartSec = "5m";
        ExecStart = pkgs.writeShellScript "handwriting-intake-backup" ''
          set -eu
          cd /mnt/nas/documents
          target=$(${pkgs.util-linux}/bin/findmnt -n -o TARGET -t nfs,nfs4,btrfs --target "$PWD")
          case "$target" in
            /mnt/nas | /mnt/nas/*) ;;
            *) echo "refusing: $PWD is not on the NAS data tier" >&2; exit 1 ;;
          esac
          destination="$PWD/handwriting-intake-backups"
          ${pkgs.coreutils}/bin/mkdir -p "$destination"
          stamp=$(${pkgs.coreutils}/bin/date -u +%Y%m%dT%H%M%S.%NZ)
          exec ${intakePackage}/bin/handwriting-intake \
            --state /var/lib/handwriting-intake snapshot --output "$destination/$stamp"
        '';
      };
    };
    services.caddy.virtualHosts."http://handwriting.internal".extraConfig = ''
      redir https://handwriting.internal{uri} 308
    '';
    services.caddy.virtualHosts."https://handwriting.internal".extraConfig = ''
      tls internal
      reverse_proxy 127.0.0.1:8766
    '';
  };
}
