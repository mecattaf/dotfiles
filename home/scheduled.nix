{
  config,
  lib,
  osConfig,
  pkgs,
  ...
}:
# Scheduled (AGENTS.md D52): the heartbeat, the one Nix-pure workflow.
# Tom, 2026-11-10: "the only nix pure workflow is the heartbeat. it gets
# a systemd timer unit." Each tick runs `scheduled tick`: it decodes the
# cron times of every agency's .agency/scheduled/*.jsonc, links one
# occurrence record per due item into the floor's inbox and, when records
# wait, starts the floor unit: agency-floor-nudge.service, a oneshot that
# runs `agency floor.nudge` once. It holds no floor logic: the floor plugin
# of the Agency core reads the inbox and judges what runs. Runbook:
# docs/scheduled.md.
let
  cfg = config.services.scheduledHeartbeat;
  scheduled = lib.getExe pkgs.scheduled;
  # The one shared value. The Master dsh profile was retired on
  # 2026-11-26 with dshd; the inbox stays at the path it had
  # (<the Master stateDir>/inbox/scheduled), now literal, so the records
  # already there are where the new floor's scheduled Source can be
  # pointed. tests/scheduled asserts the path.
  inbox = "${config.home.homeDirectory}/.agency/state/master/inbox/scheduled";
  # The systemd user unit a tick starts when records wait (pkgs/scheduled,
  # SCHEDULED_FLOOR_UNIT), or null with the nudge off: the tick then links
  # records and wakes nothing.
  floorUnit = if cfg.floorNudge then "agency-floor-nudge.service" else null;
  floorDefault = lib.optionalString (
    floorUnit != null
  ) "--set-default SCHEDULED_FLOOR_UNIT ${lib.escapeShellArg floorUnit}";
  # Tom, Claude Code and the floor run the same program, and
  # `scheduled run` and `history` find the same inbox and floor. The
  # defaults live in the installed command: Home Manager's session
  # variables reach no NAS shell (useUserPackages puts hm-session-vars.sh
  # under /etc/profiles, which ~/.bash_profile does not source; a fish login reads
  # none), nor Herdr or Claude Code. A variable set by hand still wins.
  cli = pkgs.symlinkJoin {
    name = "scheduled-${pkgs.scheduled.version}";
    paths = [ pkgs.scheduled ];
    nativeBuildInputs = [ pkgs.makeWrapper ];
    postBuild = ''
      wrapProgram $out/bin/scheduled \
        --set-default SCHEDULED_INBOX ${lib.escapeShellArg inbox} ${floorDefault}
    '';
    passthru = {
      unwrapped = pkgs.scheduled;
      inherit inbox floorUnit;
    };
    meta.mainProgram = "scheduled";
  };
in
{
  # The one switch for the floor wake: false names no floor unit (no
  # SCHEDULED_FLOOR_UNIT, no nudge unit) and the tick wakes nothing.
  # tests/scheduled evaluates it off.
  options.services.scheduledHeartbeat.floorNudge = lib.mkOption {
    type = lib.types.bool;
    default = true;
    description = "Whether a tick that leaves records waiting starts agency-floor-nudge.service.";
  };

  # The heartbeat follows the brain role, the host of the Agency core.
  config = lib.mkIf (osConfig.myFleet.has "brain") {
    home.packages = [ cli ];

    systemd.user.services.scheduled-heartbeat = {
      Unit = {
        Description = "Scheduled heartbeat: hand due occurrences to the floor";
        # A switch never kills a tick in flight; the next tick runs the
        # new generation (the paper-daemon-flush contract).
        X-RestartIfChanged = false;
        # The timer, run now and the panel all start this unit. A start
        # limit fails the timer itself (measured, home/paper.nix); a tick
        # is idempotent, so starts are unlimited.
        StartLimitIntervalSec = 0;
        # Commissioned when the master agency exists. Until then a tick
        # is skipped by this condition, never failed.
        ConditionPathIsDirectory = "%h/.agency";
      };
      Service = {
        Type = "oneshot";
        ExecStart = "${scheduled} tick";
        # systemctl, the one tool a wake calls, follows the running system,
        # never a login shell. No SCHEDULED_FLOOR_UNIT with the nudge off.
        Environment = [
          "PATH=/run/current-system/sw/bin"
          "SCHEDULED_INBOX=${inbox}"
        ]
        ++ lib.optional (floorUnit != null) "SCHEDULED_FLOOR_UNIT=${floorUnit}";
        # heartbeat.json, intake.json and .tick.lock: ~/.local/state/scheduled
        # ($STATE_DIRECTORY), never the floor's state dir.
        StateDirectory = "scheduled";
        # systemd's default is 0755; the files are 0600, keep their names private too.
        StateDirectoryMode = "0700";
        NoNewPrivileges = true;
        UMask = "0077";
        # The walk of ~ never competes with an interactive session for CPU
        # (home/harness-records.nix). A floor the tick wakes is its own unit
        # and keeps its own priority.
        Nice = 10;
        # Well past the tick lock's 60 s wait plus a wake (a --no-block
        # start returns at once), so systemd never kills a tick before it
        # logs why.
        TimeoutStartSec = "5min";
      };
    };

    # The floor unit: one `agency floor.nudge` (read the Intent folders and
    # the scheduled inbox, then run the Drain) per start. The tick starts it
    # with `systemctl --user start --no-block` when records wait and it is
    # stopped or failed; nothing else does. No retry: the next hourly tick
    # is the retry. No [Install]: no target wants it, so a switch never
    # starts it. With agency-core down the CLI exits non-zero, the unit
    # fails (journal) and the next tick that finds records waiting logs it
    # and starts it again. Never mask it: turn the nudge off instead.
    systemd.user.services.agency-floor-nudge = lib.mkIf cfg.floorNudge {
      Unit = {
        Description = "Nudge the Agency floor once: read the scheduled inbox, run the Drain";
        # Ordering only: a nudge queued while the core starts waits for it,
        # and never pulls a stopped core up.
        After = [ "agency-core.service" ];
        # A switch never kills a nudge in flight.
        X-RestartIfChanged = false;
      };
      Service = {
        Type = "oneshot";
        # The profile's command, the one Tom runs: home/agency.nix installs it
        # with the core, and the text holds no store path.
        ExecStart = "${config.home.profileDirectory}/bin/agency floor.nudge";
        # A oneshot has no start timeout by default; a hung nudge would hold
        # the unit in `activating`, and the tick starts nothing while it is.
        TimeoutStartSec = "5min";
      };
    };

    # No store path in this text: a new `scheduled` changes only the
    # service file, so fleet-update's active-unit gate passes the timer.
    systemd.user.timers.scheduled-heartbeat = {
      Unit.Description = "Scheduled heartbeat, hourly and after boot";
      Timer = {
        # Tom: "1h is a good midway between claude advertised 2-4 hrs
        # and openclaw 30min".
        OnCalendar = "hourly";
        # Linger starts the user manager at boot: one tick soon after a
        # power cut, even when no hour was missed.
        OnStartupSec = "2min";
        # A missed hour runs once at boot, never a backlog. Safe here: a
        # tick only decodes, links records and wakes.
        Persistent = true;
      };
      Install.WantedBy = [ "timers.target" ];
    };
  };
}
