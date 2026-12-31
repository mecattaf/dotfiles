{
  config,
  lib,
  osConfig,
  pkgs,
  ...
}:
# Scheduled (AGENTS.md D52): the heartbeat, the only cron job.
# Tom, 2026-12-31: "the hourly heartbeat is a MECHANIC. it's a simple cron
# job. in fact it's the ONLY cron job." Each tick runs `scheduled tick`: it
# decodes the cron times of every agency's .agency/scheduled/*.jsonc. A due
# `run` item is a command, started as its own transient user unit
# (scheduled-run-<agency>-<item>.service): no model and no floor. A due
# `prompt` item becomes one record in the floor's inbox and, when records
# wait, the tick starts the floor unit, agency-floor-nudge.service, which
# runs `agency floor.nudge` once. Runbook: docs/scheduled.md.
let
  cfg = config.services.scheduledHeartbeat;
  scheduled = lib.getExe pkgs.scheduled;
  # The one shared value: the inbox the floor's scheduled Source reads by
  # default (its `inbox` setting). tests/scheduled asserts the path.
  inbox = "${config.home.homeDirectory}/.agency/state/master/inbox/scheduled";
  # What a `run` command finds on its PATH. python3, git, gh and jq are only
  # in the per-user profile, and sudo only among the wrappers.
  runPath = "/run/wrappers/bin:${config.home.profileDirectory}/bin:/run/current-system/sw/bin";
  # The systemd user unit a tick starts when records wait (pkgs/scheduled,
  # SCHEDULED_FLOOR_UNIT), or null with the nudge off: the tick then links
  # records and wakes nothing.
  floorUnit = if cfg.floorNudge then "agency-floor-nudge.service" else null;
  floorDefault = lib.optionalString (
    floorUnit != null
  ) "--set-default SCHEDULED_FLOOR_UNIT ${lib.escapeShellArg floorUnit}";
  # Tom, Claude Code and the floor run the same program, and
  # `scheduled run` and `history` find the same inbox, PATH and floor. The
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
        --set-default SCHEDULED_INBOX ${lib.escapeShellArg inbox} \
        --set-default SCHEDULED_RUN_PATH ${lib.escapeShellArg runPath} ${floorDefault}
    '';
    passthru = {
      unwrapped = pkgs.scheduled;
      inherit inbox floorUnit runPath;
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
        Description = "Scheduled heartbeat: start what is due";
        # A switch never kills a tick in flight; the next tick runs the
        # new generation (the paper-daemon-flush contract).
        X-RestartIfChanged = false;
        # The timer and a start by hand both start this unit. A start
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
        # systemctl and systemd-run follow the running system, never a login
        # shell. No SCHEDULED_FLOOR_UNIT with the nudge off.
        Environment = [
          "PATH=/run/current-system/sw/bin"
          "SCHEDULED_INBOX=${inbox}"
          "SCHEDULED_RUN_PATH=${runPath}"
        ]
        ++ lib.optional (floorUnit != null) "SCHEDULED_FLOOR_UNIT=${floorUnit}";
        # heartbeat.json, intake.json, runs/ and .tick.lock: ~/.local/state/scheduled
        # ($STATE_DIRECTORY), never the floor's state dir.
        StateDirectory = "scheduled";
        # systemd's default is 0755; the files are 0600, keep their names private too.
        StateDirectoryMode = "0700";
        # Not inherited by a `run` command, which is its own unit.
        NoNewPrivileges = true;
        UMask = "0077";
        Nice = 10;
        # A backstop only: a tick waits for its `run` items one after another,
        # and each unit has its own limit (timeout-minutes, at most 6 h). An
        # hour mark that passes meanwhile is caught up by the next tick.
        TimeoutStartSec = "6h";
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
        # tick starts each due item once, for its latest instant.
        Persistent = true;
      };
      Install.WantedBy = [ "timers.target" ];
    };
  };
}
