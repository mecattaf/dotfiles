# Run the driver through runtime-test --allow-kvm on compute. The units below
# are the actual generated Home Manager units; only fixture paths/SSH target,
# controllable transport, shorter retry delay and a watcher environment probe
# differ from fleet source. The watcher probe tests unit lifecycle, not Wayland.
{ pkgs, home }:
let
  lib = pkgs.lib;
  command = builtins.head home.systemd.user.services.clipboard-history-sync.Service.ExecStart;
  configPath = builtins.elemAt (lib.splitString " " command) 2;
  realSync = "${pkgs.sqlite-rsync}/bin/sqlite3_rsync";
  controlledSync = pkgs.writeShellScript "clipboard-replication-control" ''
    printf 'attempt\n' >> /home/tom/attempts
    if [ -e /home/tom/offline ]; then
      exit 42
    fi
    if [ -e /home/tom/pause ]; then
      touch /home/tom/paused
      while [ -e /home/tom/pause ]; do ${pkgs.coreutils}/bin/sleep 0.02; done
    fi
    ${realSync} "$@"
    result=$?
    if [ "$result" -eq 0 ] && [ -e /home/tom/pause-after ]; then
      touch /home/tom/paused-after
      while [ -e /home/tom/pause-after ]; do ${pkgs.coreutils}/bin/sleep 0.02; done
    fi
    exit "$result"
  '';
  observedStore = pkgs.writeShellScript "clipboard-observed-store" ''
    if [ -e /home/tom/record-native ]; then
      printf '%s\n' "$BASHPID" > /home/tom/native-store-pid
    fi
    exec ${lib.getExe pkgs.clipvault} "$@"
  '';
  observedWatcher = pkgs.writeShellScript "clipboard-watcher-environment" ''
    printf '%s\n' "''${WAYLAND_DISPLAY-unset}" > /home/tom/watcher-display
    printf '%s\n' "$BASHPID" > /home/tom/watcher-pid
    exec ${pkgs.coreutils}/bin/sleep infinity
  '';
  fixture = pkgs.writeText "clipboard-history-fixture.json" (
    builtins.toJSON {
      database = "/home/tom/.local/share/clipvault/history.db";
      clipvault = toString observedStore;
      maxEntryBytes = home.services.clipboardHistory.maxEntryBytes;
      ssh = "${pkgs.clipboard-history}/bin/clipboard-history-ssh";
      sqliteRsync = toString controlledSync;
      replica = "localhost:/home/tom/replica/history.db";
      remoteExecutable = "${pkgs.sqlite-rsync}/bin/sqlite3_rsync";
    }
  );
  unit =
    name:
    lib.replaceStrings [ configPath "RestartSec=30" ] [ (toString fixture) "RestartSec=2" ] (
      builtins.readFile home.xdg.configFile."systemd/user/${name}".source
    );
  history = "${lib.getExe pkgs.clipboard-history} --config ${fixture}";
in
pkgs.testers.runNixOSTest {
  name = "clipboard-native-history";
  nodes.machine = { ... }: {
    virtualisation.memorySize = 1024;
    virtualisation.cores = 2;
    networking.hostName = "clipboard-test";
    users.users.tom = {
      isNormalUser = true;
      uid = 1000;
      linger = true;
    };
    services.openssh = {
      enable = true;
      settings.PasswordAuthentication = false;
      settings.KbdInteractiveAuthentication = false;
    };
    environment.systemPackages = [
      pkgs.python3
      pkgs.openssh
      pkgs.sqlite
      pkgs.sqlite-rsync
      pkgs.clipvault
      pkgs.clipboard-history
    ];
    systemd.user.units."clipboard-history-sync.service".text = unit "clipboard-history-sync.service";
    systemd.user.units."clipboard-history-sync.path".text = unit "clipboard-history-sync.path";
    systemd.user.units."clipboard-history-watch.service".text =
      lib.replaceStrings [ "${pkgs.wl-clipboard}/bin/wl-paste" ] [ (toString observedWatcher) ]
        (unit "clipboard-history-watch.service");
    # The upstream graphical target refuses direct manual start; Domicile
    # reaches it by its native session target and ends it via a conflict.
    systemd.user.targets.clipboard-fixture = {
      bindsTo = [ "graphical-session.target" ];
      before = [ "graphical-session.target" ];
    };
    systemd.user.targets.clipboard-fixture-shutdown.conflicts = [ "graphical-session.target" ];
    system.stateVersion = "26.11";
  };
  testScript = ''
    import json, time
    machine.start(allow_reboot=True)
    machine.wait_for_unit("multi-user.target")
    machine.wait_for_unit("user@1000.service")
    def user(command):
        return machine.succeed("su -s /bin/sh tom -c " + __import__('shlex').quote("export XDG_RUNTIME_DIR=/run/user/1000; " + command))
    def count():
        return int(machine.succeed("wc -l < /home/tom/attempts").strip())
    def caught_up():
        machine.wait_until_succeeds("test -e /home/tom/replica/history.db && ! test -e /home/tom/.local/share/clipvault/pending && ! test -e /home/tom/.local/share/clipvault/claimed")
    def same():
        return user("python3 - <<'PY'\nimport sqlite3\na=sqlite3.connect('/home/tom/.local/share/clipvault/history.db').execute('select * from clipboard order by id').fetchall()\nb=sqlite3.connect('/home/tom/replica/history.db').execute('select * from clipboard order by id').fetchall()\nassert a==b, (a,b)\nprint(len(a))\nPY")
    user("mkdir -p -m700 ~/.ssh ~/replica; ssh-keygen -q -t ed25519 -N \"\" -f ~/.ssh/id_ed25519; cat ~/.ssh/id_ed25519.pub > ~/.ssh/authorized_keys; chmod 600 ~/.ssh/authorized_keys")
    machine.succeed("awk '{print \"localhost \"$1\" \"$2}' /etc/ssh/ssh_host_ed25519_key.pub > /home/tom/.ssh/known_hosts; chown tom:users /home/tom/.ssh/known_hosts")
    user("systemctl --user daemon-reload; systemctl --user start clipboard-history-sync.path clipboard-history-sync.service")
    machine.succeed("test ! -e /home/tom/replica/history.db")
    with subtest("generated watcher inherits session environment and stops with native target"):
        user("systemctl --user enable clipboard-history-watch.service; systemctl --user set-environment WAYLAND_DISPLAY=clipboard-fixture; systemctl --user start clipboard-fixture.target")
        machine.wait_until_succeeds("test $(cat /home/tom/watcher-display) = clipboard-fixture")
        pid=int(machine.succeed("cat /home/tom/watcher-pid").strip())
        user("systemctl --user start clipboard-fixture-shutdown.target")
        machine.wait_until_succeeds("! kill -0 " + str(pid))
        user("systemctl --user set-environment WAYLAND_DISPLAY=clipboard-fixture-2; systemctl --user start clipboard-fixture.target")
        machine.wait_until_succeeds("test $(cat /home/tom/watcher-display) = clipboard-fixture-2")
        user("systemctl --user start clipboard-fixture-shutdown.target")
    with subtest("first ignored whitespace copy does not create origin or pending work"):
        user("printf '   ' | ${history} store")
        machine.succeed("test ! -e /home/tom/.local/share/clipvault/history.db; test ! -e /home/tom/.local/share/clipvault/pending")
    with subtest("offline copy retries without another copy event"):
        user("touch ~/offline; printf x | ${history} store")
        machine.wait_until_succeeds("test -e /home/tom/.local/share/clipvault/claimed && test $(wc -l < /home/tom/attempts) -ge 2")
        before=count()
        time.sleep(0.6)
        assert count() <= before+1, "retry must back off"
        user("rm ~/offline")
        caught_up()
        same()
    with subtest("copy during active replication is not cleared by older job"):
        user("touch ~/pause; printf paused-copy | ${history} store")
        machine.wait_until_succeeds("test -e /home/tom/paused")
        user("python3 - <<'PY'\nimport concurrent.futures, subprocess, shlex\ndef capture(i):\n    subprocess.run(shlex.split('${history}')+['store'],input=('concurrent-copy-'+str(i)).encode(),check=True)\nwith concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:\n    list(pool.map(capture, range(16)))\nPY")
        machine.succeed("test -e /home/tom/.local/share/clipvault/pending")
        user("rm ~/pause")
        caught_up()
        same()
    with subtest("copy after snapshot and before job exit is delivered"):
        user("touch ~/pause-after; printf before-final | ${history} store")
        machine.wait_until_succeeds("test -e /home/tom/paused-after")
        user("printf after-final | ${history} store; rm ~/pause-after")
        caught_up()
        same()
    with subtest("killed capture parent cannot release a still-running native store lock"):
        user("touch ~/record-native ~/feed-open; mkfifo ~/capture-fifo")
        user("systemd-run --user --unit=clipboard-fixture-feeder /bin/sh -c 'exec 3>/home/tom/capture-fifo; printf parent-crash-copy >&3; while test -e /home/tom/feed-open; do sleep 0.02; done'")
        user("systemd-run --user --unit=clipboard-fixture-store --property=KillMode=process /bin/sh -c 'exec ${history} store < /home/tom/capture-fifo'")
        machine.wait_until_succeeds("test -s /home/tom/native-store-pid; readlink /proc/$(cat /home/tom/native-store-pid)/exe | grep /clipvault$")
        user("systemctl --user kill --kill-whom=main --signal=KILL clipboard-fixture-store.service")
        machine.succeed("kill -0 $(cat /home/tom/native-store-pid); ls -l /proc/$(cat /home/tom/native-store-pid)/fd | grep capture.lock; ! flock -n /home/tom/.local/share/clipvault/capture.lock true")
        machine.succeed("test -e /home/tom/.local/share/clipvault/pending; test ! -e /home/tom/.local/share/clipvault/claimed")
        user("rm ~/feed-open ~/record-native")
        caught_up()
        same()
        user("python3 - <<'PY'\nimport sqlite3\nc=sqlite3.connect('/home/tom/.local/share/clipvault/history.db')\nassert c.execute(\"select count(*) from clipboard where content=?\", (b'parent-crash-copy',)).fetchone()[0]==1\nPY")
    with subtest("claimed-only interrupted job catches up at boot"):
        user("touch ~/pause; printf survive-reboot | ${history} store")
        machine.wait_until_succeeds("test -e /home/tom/paused && test -e /home/tom/.local/share/clipvault/claimed")
        user("systemctl --user stop clipboard-history-sync.path clipboard-history-sync.service; rm ~/pause ~/paused; systemctl --user enable clipboard-history-sync.path clipboard-history-sync.service")
        machine.reboot()
        machine.wait_for_unit("user@1000.service")
        caught_up()
        same()
    with subtest("absent origin never overwrites existing replica"):
        user("systemctl --user stop clipboard-history-sync.path clipboard-history-sync.service; mv ~/.local/share/clipvault/history.db ~/.local/share/clipvault/saved.db; touch ~/.local/share/clipvault/pending")
        before=machine.succeed("sha256sum /home/tom/replica/history.db").split()[0]
        code,output=machine.execute("su -s /bin/sh tom -c '${history} sync'")
        assert code!=0, output
        assert before==machine.succeed("sha256sum /home/tom/replica/history.db").split()[0]
        machine.succeed("test -e /home/tom/.local/share/clipvault/pending")
        user("mv ~/.local/share/clipvault/saved.db ~/.local/share/clipvault/history.db; systemctl --user start clipboard-history-sync.path clipboard-history-sync.service")
        caught_up()
    with subtest("markerless startup/manual catch-up includes direct native CLI mutations"):
        user("systemctl --user stop clipboard-history-sync.path clipboard-history-sync.service; printf direct-native | ${lib.getExe pkgs.clipvault} --database ~/.local/share/clipvault/history.db store --max-entries 0 --max-entry-age 0s")
        machine.succeed("test ! -e /home/tom/.local/share/clipvault/pending; test ! -e /home/tom/.local/share/clipvault/claimed")
        user("systemctl --user start clipboard-history-sync.path clipboard-history-sync.service")
        caught_up()
        same()
    with subtest("sensitive/cleared selection does not erase durable history"):
        before=same()
        user("printf secret | CLIPBOARD_STATE=sensitive ${history} store; CLIPBOARD_STATE=clear ${history} store < /dev/null")
        assert same()==before
    with subtest("private persistent directory and no runaway failed unit"):
        machine.succeed("test $(stat -c %a /home/tom/.local/share/clipvault) = 700; test $(stat -c %a /home/tom/.local/share/clipvault/history.db) = 600")
        user("systemctl --user is-active clipboard-history-sync.path; ! systemctl --user is-failed clipboard-history-sync.service")
        print(json.dumps({"result":"PASS","entries":same().strip(),"attempts":count()}))
  '';
}
