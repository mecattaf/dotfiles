{
  config,
  inputs,
  lib,
  osConfig,
  pkgs,
  ...
}:
let
  cfg = config.services.clipboardHistory;
  isBrain = osConfig.myFleet.has "brain";
  # NAS's stable nixpkgs carries an older SQLite (3.51.2 on 2026-12-08, below
  # the 3.51.3 WAL-reset fix that pkgs/clipvault.nix asserts). Both endpoints
  # deliberately use the unstable `nixpkgs` input's sqlite-rsync instead,
  # independently of NAS userspace. The version is whatever that input pins
  # (3.53.3 on 2026-12-08); read it from the lock, not from this comment.
  sqliteRsync = inputs.nixpkgs.legacyPackages.${pkgs.stdenv.hostPlatform.system}.sqlite-rsync;
  directory = "${config.xdg.dataHome}/clipvault";
  database = "${directory}/history.db";
  history = pkgs.clipboard-history;
  configuration = pkgs.writeText "clipboard-history.json" (
    builtins.toJSON {
      inherit database;
      clipvault = lib.getExe pkgs.clipvault;
      maxEntryBytes = cfg.maxEntryBytes;
      sqliteRsync = "${sqliteRsync}/bin/sqlite3_rsync";
      ssh = "${history}/bin/clipboard-history-ssh";
      replica = "nas:/home/tom/.local/share/clipvault/replicas/client/history.db";
      remoteExecutable = "/etc/profiles/per-user/tom/bin/sqlite3_rsync";
    }
  );
  command = "${lib.getExe history} --config ${configuration}";
in
{
  options.services.clipboardHistory = {
    enable = lib.mkEnableOption "persistent local Wayland clipboard history and one-way NAS replication";
    maxEntryBytes = lib.mkOption {
      type = lib.types.ints.positive;
      default = 32 * 1024 * 1024;
      description = "Maximum accepted history item size; larger entries are omitted by Clipvault.";
    };
  };
  config = lib.mkMerge [
    { services.clipboardHistory.enable = lib.mkDefault (osConfig.networking.hostName == "client"); }
    (lib.mkIf isBrain {
      home.packages = [ sqliteRsync ];
      # This is an ordinary private replica in persistent NAS home, not a
      # writable clipboard manager or a GUI service on the agent host.
      home.activation.clipboardReplica = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        run ${pkgs.coreutils}/bin/install -d -m0700 "$HOME/.local/share/clipvault/replicas/client"
      '';
    })
    (lib.mkIf cfg.enable {
      assertions = [
        {
          assertion = osConfig.myFleet.has "seat";
          message = "Clipboard capture belongs on the physical Wayland seat.";
        }
      ];
      home.packages = [
        pkgs.clipvault
        history
        sqliteRsync
      ];
      home.sessionVariables = {
        CLIPVAULT_DB = database;
        CLIPVAULT_MAX_ENTRIES = "0";
        CLIPVAULT_MAX_AGE = "0s";
        CLIPVAULT_MAX_LENGTH = toString cfg.maxEntryBytes;
      };
      # The client uses persistent ext4 home, not an ephemeral root/home
      # impermanence scheme. Keep the whole directory (DB, WAL, SHM, markers).
      systemd.user.tmpfiles.rules = [ "d ${directory} 0700 - - -" ];
      systemd.user.services.clipboard-history-watch = {
        Unit = {
          Description = "Capture local Wayland clipboard history";
          Requisite = [ "graphical-session.target" ];
          PartOf = [ "graphical-session.target" ];
          After = [ "graphical-session.target" ];
          StartLimitIntervalSec = 0;
        };
        Service = {
          Type = "simple";
          ExecStart = "${pkgs.wl-clipboard}/bin/wl-paste --watch ${command} store";
          Restart = "on-failure";
          RestartSec = 10;
          UMask = "0077";
        };
        Install.WantedBy = [ "graphical-session.target" ];
      };
      # A stray `systemctl stop` left the recorder dead from 22 December on. With
      # Upholds= systemd starts it again while the session is up (#932). Written
      # as a drop-in because Home Manager links WantedBy and RequiredBy only.
      xdg.configFile."systemd/user/graphical-session.target.d/clipboard-history.conf".text = ''
        [Unit]
        Upholds=clipboard-history-watch.service
      '';
      systemd.user.paths.clipboard-history-sync = {
        Unit.Description = "Deliver pending clipboard history after local capture";
        Path = {
          PathExists = [
            "${directory}/pending"
            "${directory}/claimed"
          ];
          Unit = "clipboard-history-sync.service";
          TriggerLimitIntervalSec = 0;
        };
        Install.WantedBy = [ "default.target" ];
      };
      systemd.user.services.clipboard-history-sync = {
        Unit = {
          Description = "Replicate local history through SQLite's native protocol";
          StartLimitIntervalSec = 0;
        };
        Service = {
          Type = "oneshot";
          ExecStart = "${command} sync";
          Restart = "on-failure";
          RestartSec = 30;
          TimeoutStartSec = "infinity";
          UMask = "0077";
        };
        # Also catch up at login/boot without waiting for another copy.
        Install.WantedBy = [ "default.target" ];
      };
    })
  ];
}
