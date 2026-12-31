{ pkgs, configurations }:
let
  inherit (pkgs) lib;
  nas = configurations.nas.config;
  hm = nas.home-manager.users.tom;
  units = hm.systemd.user;
  timer = units.timers.scheduled-heartbeat;
  tick = units.services.scheduled-heartbeat;
  nudge = units.services.agency-floor-nudge;
  scheduled = configurations.nas.pkgs.scheduled;
  # The installed command: the package wrapped with the inbox and the floor
  # unit as defaults (home/scheduled.nix), since no NAS shell reads session
  # variables.
  cliOf = home: lib.findFirst (p: p ? floorUnit && p ? unwrapped) null home.home.packages;
  cli = cliOf hm;
  floorUnit = "agency-floor-nudge.service";
  # The way back: the one switch turned off, evaluated here so turning the
  # nudge off is never a first evaluation.
  off =
    (configurations.nas.extendModules {
      modules = [
        { home-manager.users.tom.services.scheduledHeartbeat.floorNudge = lib.mkForce false; }
      ];
    }).config.home-manager.users.tom;
  offCli = cliOf off;
  offEnvironment = lib.toList off.systemd.user.services.scheduled-heartbeat.Service.Environment;
  timersOf =
    name:
    let
      users = configurations.${name}.config.home-manager.users;
    in
    builtins.attrNames (users.tom.systemd.user.timers or { });
  storeFree = unit: !(lib.hasInfix "/nix/store/" (builtins.toJSON unit));
  targets = map (f: f.target) (builtins.attrValues hm.home.file);
  # The one shared value (docs/scheduled.md): the inbox the floor's
  # scheduled Source reads.
  inbox = "/home/tom/.agency/state/master/inbox/scheduled";
  # python3, git, gh and jq are only in the per-user profile.
  runPath = "/run/wrappers/bin:/etc/profiles/per-user/tom/bin:/run/current-system/sw/bin";
  environment = lib.toList tick.Service.Environment;
in
assert
  timer.Timer == {
    OnCalendar = "hourly";
    OnStartupSec = "2min";
    Persistent = true;
  };
assert timer.Install.WantedBy == [ "timers.target" ];
assert storeFree timer;
assert tick.Service.Type == "oneshot";
assert tick.Unit.X-RestartIfChanged == false;
assert tick.Unit.StartLimitIntervalSec == 0;
assert lib.toList tick.Service.ExecStart == [ "${lib.getExe scheduled} tick" ];
# Its whole environment: PATH, the inbox, the PATH of `run` commands and the
# floor unit it starts when records wait.
assert tick.Unit.ConditionPathIsDirectory == "%h/.agency";
assert
  environment == [
    "PATH=/run/current-system/sw/bin"
    "SCHEDULED_INBOX=${inbox}"
    "SCHEDULED_RUN_PATH=${runPath}"
    "SCHEDULED_FLOOR_UNIT=${floorUnit}"
  ];
assert cli != null && cli.unwrapped == scheduled;
assert cli.inbox == inbox && cli.floorUnit == floorUnit;
# The floor unit: one `agency floor.nudge` per start, from the profile's
# command, which home/agency.nix installs there (useUserPackages). Wanted by
# no target, so a switch never starts it; ordered after the core, never
# pulling it up; no store path in its text.
assert nudge.Service.Type == "oneshot";
assert
  lib.toList nudge.Service.ExecStart == [ "/etc/profiles/per-user/tom/bin/agency floor.nudge" ];
assert nas.home-manager.useUserPackages;
assert lib.any (p: lib.getName p == "agency") hm.home.packages;
assert nudge.Service.TimeoutStartSec == "5min";
assert !(nudge.Service ? Restart);
assert !(nudge ? Install);
assert !(hm.xdg.configFile ? "systemd/user/default.target.wants/agency-floor-nudge.service");
assert nudge.Unit.After == [ "agency-core.service" ];
assert !(nudge.Unit ? Wants) && !(nudge.Unit ? Requires) && !(nudge.Unit ? BindsTo);
assert nudge.Unit.X-RestartIfChanged == false;
assert storeFree nudge;
# The switch off: no floor unit named, no nudge unit, the heartbeat's
# environment without it.
assert !(off.systemd.user.services ? agency-floor-nudge);
assert
  offEnvironment == [
    "PATH=/run/current-system/sw/bin"
    "SCHEDULED_INBOX=${inbox}"
    "SCHEDULED_RUN_PATH=${runPath}"
  ];
assert offCli != null && offCli.inbox == inbox && offCli.floorUnit == null;
assert !(off.home.sessionVariables ? SCHEDULED_FLOOR_UNIT);
assert !(hm.home.sessionVariables ? SCHEDULED_INBOX);
assert !(hm.home.sessionVariables ? SCHEDULED_FLOOR_UNIT);
# Not declared on the NAS.
assert !(units.services ? factory-floor);
assert !(units.services ? scheduled-panel-tunnel);
assert !(nas ? dshd);
assert !(hm.programs.dsh ? master);
assert tick.Service.Nice == 10;
# A tick waits for its `run` items; each has its own, shorter limit.
assert tick.Service.TimeoutStartSec == "6h";
# Its own state is systemd's StateDirectory, never inside .agency/state.
assert tick.Service.StateDirectory == "scheduled";
assert tick.Service.StateDirectoryMode == "0700";
assert !(lib.any (e: lib.hasPrefix "SCHEDULED_STATE_DIR=" e) environment);
assert !(lib.hasInfix "--state-dir" (toString tick.Service.ExecStart));
assert !(tick ? Install);
assert !(builtins.elem scheduled hm.home.packages);
assert !(lib.any (t: lib.hasPrefix ".agency" t) targets);
# The heartbeat is the only clock: the two morning units keep no timer.
assert timersOf "nas" == [ "scheduled-heartbeat" ];
assert units.services ? paper-daemon-flush && units.services ? speech-queue;
assert lib.all (h: !(builtins.elem "scheduled-heartbeat" (timersOf h))) [
  "client"
  "strix-coordinator"
  "strix-worker"
];
# The tests run on a writable copy of the package plus the suite from the
# source tree: the test stubs' `#!/usr/bin/env node` needs patchShebangs (the build sandbox has no
# /usr/bin/env). Node 24 refuses `node --test test/`, so the glob names the files.
pkgs.runCommand "scheduled" { nativeBuildInputs = [ scheduled.node ]; } ''
  export HOME=$TMPDIR
  cp -r ${scheduled}/share/scheduled $TMPDIR/scheduled
  chmod -R u+w $TMPDIR/scheduled
  # The suite and its stubs stay out of the installed package.
  test ! -e $TMPDIR/scheduled/test
  cp -r ${../../pkgs/scheduled/test} $TMPDIR/scheduled/test
  chmod -R u+w $TMPDIR/scheduled/test
  cd $TMPDIR/scheduled
  patchShebangs test
  node --test 'test/*.test.mjs'
  ${lib.getExe scheduled} --version
  # The installed command carries the inbox and floor unit defaults, and a
  # variable set by hand still wins (makeWrapper --set-default). With the
  # switch off, no floor unit default.
  grep -qxF "export SCHEDULED_INBOX=\''${SCHEDULED_INBOX-'${inbox}'}" ${lib.getExe cli}
  grep -qxF "export SCHEDULED_FLOOR_UNIT=\''${SCHEDULED_FLOOR_UNIT-'${floorUnit}'}" ${lib.getExe cli}
  grep -qxF "export SCHEDULED_INBOX=\''${SCHEDULED_INBOX-'${inbox}'}" ${lib.getExe offCli}
  grep -qxF "export SCHEDULED_RUN_PATH=\''${SCHEDULED_RUN_PATH-'${runPath}'}" ${lib.getExe cli}
  if grep -q SCHEDULED_FLOOR ${lib.getExe offCli}; then exit 1; fi
  ${lib.getExe cli} --version
  # The rendered floor unit: no [Install] section, the one command.
  unit=${hm.xdg.configFile."systemd/user/agency-floor-nudge.service".source}
  grep -qxF 'ExecStart=/etc/profiles/per-user/tom/bin/agency floor.nudge' "$unit"
  if grep -q '^\[Install\]' "$unit"; then echo "$unit has [Install]"; exit 1; fi
  touch $out
''
