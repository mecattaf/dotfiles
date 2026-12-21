"""Native NAS station contracts, with fake RPC replies and captured execs.

No SSH, user manager or core is contacted. The old remote-command tests retain
the explicit plain-shell escape route; these exercise the native default.
"""
import base64
import copy
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import sys
import unittest
from unittest import mock

BIN = Path(os.environ.get("DOTFILES_BIN", Path(__file__).resolve().parents[2] / "home/dot_local/bin"))


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(BIN / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ExecCaptured(BaseException):
    def __init__(self, binary, argv, env):
        self.binary, self.argv, self.env = binary, argv, env


class TTY(io.StringIO):
    def isatty(self):
        return True

    def fileno(self):
        return 1


class NativeTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dt = load("domicile-terminal")
        cls.station = load("hc-station")

    def setUp(self):
        self.env = {"HOME": "/home/a user", "USER": "tester", "PATH": "/bin",
                    "TERM": "xterm-kitty", "LANG": "C.UTF-8"}
        self.target = shlex.quote(self.env["HOME"] + "/.local/bin/domicile-hc-via")
        self.route = {"name": "nas", "target": self.target, "via": True, "session": None}
        self.calls = []

    def ensure(self, reply):
        def fake(station, env, method, params):
            self.calls.append((method, copy.deepcopy(params)))
            return reply(method, params)
        with mock.patch.object(self.dt, "local_call", side_effect=fake):
            return self.dt.ensure_machine(self.station, self.env)

    def test_existing_correct_machine_is_read_only_and_idempotent(self):
        for _ in range(2):
            self.ensure(lambda method, params: {"machines": [self.route]})
        self.assertTrue(self.calls)
        self.assertTrue(all(method == "machine.list" for method, _ in self.calls), self.calls)

    def test_absent_machine_is_registered_without_install_or_update(self):
        added = False
        def reply(method, params):
            nonlocal added
            if method == "machine.list":
                return {"machines": [self.route] if added else []}
            self.assertEqual(method, "machine.add")
            self.assertEqual(params, {"name": "nas", "via": self.target})
            added = True
            return {"machine": self.route}
        self.ensure(reply)
        self.assertEqual(sum(m == "machine.add" for m, _ in self.calls), 1)
        self.assertTrue(all(m in ("machine.list", "machine.add") for m, _ in self.calls))

    def test_existing_route_is_never_silently_overwritten(self):
        for changes in ({"target": "ssh other-host"}, {"via": False}, {"session": "scratch"}):
            with self.subTest(changes=changes):
                self.calls.clear()
                route = dict(self.route, **changes)
                with self.assertRaises(self.station.Unavailable):
                    self.ensure(lambda method, params: {"machines": [route]})
                self.assertTrue(all(m == "machine.list" for m, _ in self.calls), self.calls)

    def test_a_concurrent_registration_is_accepted_only_after_rechecking_the_route(self):
        for final_route, succeeds in ((self.route, True), (dict(self.route, target="ssh attacker"), False)):
            with self.subTest(route=final_route):
                self.calls.clear()
                lists = 0
                def reply(method, params):
                    nonlocal lists
                    if method == "machine.list":
                        lists += 1
                        return {"machines": [] if lists == 1 else [final_route]}
                    self.assertEqual(method, "machine.add")
                    raise self.station.Unavailable("already_exists", "another launcher registered nas")
                if succeeds:
                    self.ensure(reply)
                else:
                    with self.assertRaises(self.station.Unavailable):
                        self.ensure(reply)
                self.assertGreaterEqual(lists, 2)
                self.assertEqual(sum(m == "machine.add" for m, _ in self.calls), 1)

    def launch(self, argv=(), reply=None, exec_error=None, plain_status=None):
        self.out, self.err = TTY(), TTY()
        self.execs = []
        self.shell_calls = []
        def fake_call(station, env, method, params, *, may_start=True):
            if "--list-views" in argv or "--open-url" in argv:
                self.assertEqual(may_start, not self.calls and ("--connect" in argv or "--open-url" in argv))
            else:
                self.assertTrue(may_start)
            self.calls.append((method, copy.deepcopy(params)))
            if reply is not None:
                return reply(method, params)
            if method == "machine.list":
                return {"machines": [self.route]}
            if method == "terminal.run":
                return {"address": "nas/t7", "state": "live"}
            if method == "terminal.get":
                return {"address": "nas/t7", "state": "live"}
            raise AssertionError(f"unexpected RPC {method}")
        def capture(binary, args, env):
            self.execs.append((binary, args, env))
            if exec_error:
                raise exec_error
            raise ExecCaptured(binary, args, env)
        def direct_shell(args, env):
            self.shell_calls.append((args, env))
            if plain_status is None:
                raise AssertionError("unexpected SSH/shell fallback")
            return plain_status
        with mock.patch.dict(os.environ, self.env, clear=True), \
             mock.patch.object(self.dt, "station_module", return_value=self.station), \
             mock.patch.object(self.dt, "local_call", side_effect=fake_call), \
             mock.patch.object(self.dt, "kitty_version", return_value="0.50.0"), \
             mock.patch.object(self.station, "xterm_kitty_resolves", return_value=True), \
             mock.patch.object(self.station, "tty_size", return_value={"cols": 132, "rows": 43}), \
             mock.patch.object(self.station, "hc_bin", return_value=sys.executable), \
             mock.patch.object(self.dt.os, "execve", side_effect=capture), \
             mock.patch.object(self.dt.os, "execvpe", side_effect=capture), \
             mock.patch.object(self.dt.os, "chdir") as chdir, \
             mock.patch.object(self.dt.subprocess, "call", side_effect=direct_shell), \
             mock.patch.object(self.dt.sys, "stdin", TTY()), \
             mock.patch.object(self.dt.sys, "stdout", self.out), \
             mock.patch.object(self.dt.sys, "stderr", self.err), \
             mock.patch("builtins.input", return_value=""):
            try:
                return self.dt.main(list(argv))
            except ExecCaptured as captured:
                captured.chdir = chdir.call_args
                return captured

    def test_new_station_is_created_on_nas_with_identity_and_local_clipboard_address(self):
        cwd = "/home/tom/it's a $(touch PWNED); `reboot` folder"
        result = self.launch(["--cwd", cwd, "--seat", "test-seat"])
        self.assertIsInstance(result, ExecCaptured)
        runs = [p for m, p in self.calls if m == "terminal.run"]
        self.assertEqual(len(runs), 1)
        params = runs[0]
        self.assertEqual(params["on"], "nas")
        self.assertEqual(params["cwd"], cwd)
        self.assertIs(params["no_parent"], True)
        self.assertIs(params["no_notify"], True)
        self.assertEqual(params["labels"], {"owner": "tester", "ui": "kitty", "kind": "shell", "seat": "test-seat"})
        self.assertEqual(params["env"], {"TERM": "xterm-kitty", "TERM_PROGRAM": "kitty",
                                         "COLORTERM": "truecolor", "TERM_PROGRAM_VERSION": "0.50.0"})
        self.assertNotIn("argv", params)
        self.assertNotIn("keep", params)
        self.assertEqual(result.argv[1:], ["attach", "--history", "2000", "nas/t7"])
        mark = base64.b64encode(b"t7").decode()
        self.assertIn(f"\033]1337;SetUserVar=hc_addr={mark}\033\\", self.out.getvalue())
        self.assertNotIn(base64.b64encode(b"nas/t7").decode(), self.out.getvalue())

    def test_reattach_does_not_create_a_new_station(self):
        result = self.launch(["--attach", "t7"])
        self.assertIsInstance(result, ExecCaptured)
        self.assertTrue(all(m != "terminal.run" for m, _ in self.calls), self.calls)
        self.assertEqual(result.argv[-1], "nas/t7")

    def test_reopen_only_launches_an_exact_live_station_and_relabels_its_new_viewer(self):
        self.env.update(KITTY_PID=str(os.getppid()), XDG_ACTIVATION_TOKEN="launch-token")
        self.launch()
        created, = [p for m, p in self.calls if m == "terminal.run"]
        label = created["labels"]["domicile.viewer"]
        fd = os.pidfd_open(os.getppid())
        try:
            inode = os.fstat(fd).st_ino
        finally:
            os.close(fd)
        self.calls.clear()

        def reply(method, params):
            if method == "machine.list":
                return {"machines": [self.route]}
            if method == "terminal.list":
                self.assertEqual(params, {"labels": {"domicile.viewer": label}})
                return {"terminals": [{"address": "nas/t1a", "state": "live", "labels": params["labels"]}]}
            if method == "terminal.label":
                self.assertEqual(params["terminal"], "nas/t1a")
                self.assertEqual(params["labels"], {"domicile.viewer": label})
                return {"address": "nas/t1a"}
            raise AssertionError(f"unexpected RPC {method}")

        launch = self.launch(["--reopen", str(os.getppid()), str(inode)], reply)
        self.assertEqual(Path(launch.binary).name, "domicile-apps")
        self.assertEqual(launch.argv[1:], ["terminal", "--attach", "t1a"])
        self.assertEqual(launch.env["XDG_ACTIVATION_TOKEN"], "launch-token")
        attached = self.launch(launch.argv[2:], reply)
        self.assertEqual(attached.argv[-1], "nas/t1a")
        self.assertEqual([m for m, _ in self.calls].count("terminal.label"), 1)

    def test_reopen_rejects_missing_ambiguous_stale_or_non_nas_stations(self):
        for changes in ([], [{}, {}], [{"state": "finished"}], [{"address": "else/t7"}],
                        [{"address": "nas/t7;echo unsafe"}], [{"labels": {"domicile.viewer": "old"}}]):
            with self.subTest(changes=changes):
                self.calls.clear()

                def reply(method, params):
                    if method == "machine.list":
                        return {"machines": [self.route]}
                    self.assertEqual(method, "terminal.list")
                    row = {"state": "live", "address": "nas/t7", "labels": params["labels"]}
                    return {"terminals": [dict(row, **change) for change in changes]}

                self.assertEqual(self.launch(["--reopen", "5", "70"], reply), self.station.EX_UNAVAILABLE)
                self.assertEqual(self.execs, [])
                self.assertEqual(self.shell_calls, [])

    def test_list_views_returns_only_live_scoped_matches_and_no_raw_labels(self):
        def reply(method, params):
            self.assertEqual(method, "terminal.list")
            scope = {"owner": "tester", "ui": "kitty", "kind": "shell", "seat": "zenbook"}
            self.assertEqual(params, {})
            label = self.dt.viewer_label("14", "71")
            rows = [
                {"address": "nas/t1a", "state": "live", "labels": scope, "title": "Old terminal"},
                {"address": "nas/t2", "state": "live", "labels": {**scope, "domicile.viewer": label},
                 "title": "My \u202echat\r\n", "cwd": "/private", "argv": ["private"]},
                {"address": "nas/t3", "state": "live", "labels": {**scope, "seat": "other"}},
                {"address": "nas/t4", "state": "live", "labels": {**scope, "owner": "other"}},
                {"address": "nas/t5", "state": "finished", "labels": scope},
                {"address": "nas/t6", "state": "live", "labels": {**scope, "domicile.viewer": "bad"}},
                {"address": "nas/t7;echo", "state": "live", "labels": scope},
                {"address": "else/t7", "state": "live", "labels": scope},
                {"address": "nas/t8", "state": "live",
                 "labels": {**scope, "domicile.viewer": self.dt.viewer_label("14", "72")}},
            ]
            return {"machines": [dict(self.route, state="connected")], "terminals": rows}

        self.assertEqual(self.launch(["--list-views", "14", "71", "15", "73"], reply), 0)
        self.assertEqual(json.loads(self.out.getvalue()), [
            {"address": "nas/t8", "title": "terminal://nas/t8", "viewer": None, "agent": None, "activity": None},
            {"address": "nas/t2", "title": "My chat", "viewer": 14, "agent": None, "activity": None},
            {"address": "nas/t1a", "title": "Old terminal", "viewer": None, "agent": None, "activity": None}])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.execs, [])
        self.assertEqual(self.shell_calls, [])

    def test_explicit_provider_is_separate_from_the_harness_and_optional(self):
        def reply(method, params):
            self.assertEqual((method, params), ("terminal.list", {}))
            rows = [
                {"address": "nas/t1", "state": "live", "labels": {"domicile.provider": "Groq",
                 "floor.agent": "dsh-tui", "floor.ticket": "private"}},
                {"address": "nas/t2", "state": "live", "labels": {"domicile.provider": "gufo"}},
                {"address": "nas/t3", "state": "live", "labels": {"domicile.provider": "gufo", "seat": "other"}},
            ]
            for n, value in enumerate((None, "bad/path", "a" * 49, 42, "a b", "a\nb"), start=4):
                rows.append({"address": f"nas/t{n}", "state": "live", "title": "OpenRouter",
                             "labels": {"domicile.provider": value}, "argv": ["private"],
                             "status": {"app": "codex", "msg": "private"}})
            return {"machines": [dict(self.route, state="connected")], "terminals": rows}

        self.assertEqual(self.launch(["--list-views"], reply), 0)
        views = json.loads(self.out.getvalue())
        self.assertEqual([(v["address"], v.get("provider"), v["agent"]) for v in views if "provider" in v],
                         [("nas/t2", "gufo", None), ("nas/t1", "groq", "dsh-tui")])
        self.assertEqual(len(views), 8)
        self.assertNotIn("private", self.out.getvalue())
        self.assertEqual(len(self.calls), 1)

    def test_list_views_omits_ambiguous_addresses_and_viewer_labels(self):
        def reply(method, params):
            scope = {"owner": "tester", "ui": "kitty", "kind": "shell", "seat": "zenbook"}
            label = self.dt.viewer_label("17", "44")
            rows = [{"address": "nas/t1", "state": "live", "labels": scope}] * 2
            rows.extend({"address": address, "state": "live", "labels": {**scope, "domicile.viewer": label}}
                        for address in ("nas/t2", "nas/t3"))
            return {"machines": [dict(self.route, state="connected")], "terminals": rows}
        self.assertEqual(self.launch(["--list-views", "17", "44"], reply), 0)
        self.assertEqual(json.loads(self.out.getvalue()), [])

    def test_list_views_does_not_register_connect_or_use_untrusted_machine(self):
        connected = dict(self.route, state="connected")
        for machines in ([], [dict(self.route, state="connecting")], [connected, connected],
                         [dict(connected, target="untrusted")], [dict(connected, session="other")]):
            with self.subTest(machines=machines):
                self.calls.clear()
                def reply(method, params):
                    return {"machines": machines, "terminals": []}
                self.assertEqual(self.launch(["--list-views"], reply), self.station.EX_UNAVAILABLE)
                self.assertEqual([m for m, _ in self.calls], ["terminal.list"])
                self.assertEqual(self.out.getvalue(), "")
                self.assertEqual(self.execs, [])

    def test_native_agent_and_floor_worker_are_visible_without_private_metadata(self):
        def reply(method, params):
            self.assertEqual((method, params), ("terminal.list", {}))
            floor = {"floor.agent": "claude", "floor.ticket": "private", "floor.worker": "private"}
            native = {"address": "nas/t10", "state": "live", "labels": {}, "title": "Agent",
                      "status": {"state": "working", "app": "codex", "msg": "private"}}
            rows = [
                native,
                dict(native, address="nas/t11", labels=floor, status=None, title="", name="Reviewer"),
                dict(native, address="nas/t12", labels={"owner": "another"}),
                dict(native, address="nas/t13", labels={"ui": "kitty"}),
                dict(native, address="nas/t14", labels={"seat": "other"}),
                dict(native, address="nas/t15", labels={"domicile.viewer": self.dt.viewer_label("99", "17")},
                     status={"app": "bad /name", "state": "hidden", "msg": "private"}),
            ]
            return {"machines": [dict(self.route, state="connected")], "terminals": rows}

        self.assertEqual(self.launch(["--list-views", "99", "17"], reply), 0)
        self.assertEqual(json.loads(self.out.getvalue()), [
            {"address": "nas/t15", "title": "Agent", "viewer": 99, "agent": None, "activity": None},
            {"address": "nas/t11", "title": "Reviewer", "viewer": None, "agent": "claude", "activity": None},
            {"address": "nas/t10", "title": "Agent", "viewer": None, "agent": "codex", "activity": "working"}])

    def test_open_url_dispatches_exactly_one_checked_shell_action(self):
        def reply(method, params):
            self.assertEqual((method, params), ("terminal.list", {}))
            rows = [{"address": "nas/t17t", "state": "live", "labels": {"floor.agent": "claude"}}]
            return {"machines": [dict(self.route, state="connected")], "terminals": rows}
        url = "terminal://nas/t17t"
        result = self.launch(["--open-url", url], reply)
        self.assertIsInstance(result, ExecCaptured)
        self.assertEqual(result.argv, ["domicile", "send-shell", "terminal-url", url])
        self.assertEqual(self.calls, [("terminal.list", {})])

    def test_rejects_malformed_terminal_links_before_contacting_hc(self):
        for url in ["terminal://other/t7", "terminal://nas/t7?x=1", "terminal://nas/t7#foo",
                    "terminal://nas/t7/", "terminal://nas/%747", "terminal://nas/t7;echo",
                    "terminal://user@nas/t7", "terminal://nas:22/t7", "nas/t7", "terminal://nas/t7\n"]:
            with self.subTest(url=url), self.assertRaises(SystemExit):
                self.launch(["--open-url", url])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.execs, [])

    def test_stale_ambiguous_and_unknown_stations_never_launch_anything(self):
        live = {"address": "nas/t7", "state": "live", "labels": {}}
        for rows in [[], [dict(live, state="finished")], [live, live],
                     [dict(live, labels={"owner": "another"})], [dict(live, address="nas/t70")]]:
            self.calls.clear()
            def reply(method, params):
                return {"machines": [dict(self.route, state="connected")], "terminals": rows}
            self.assertEqual(self.launch(["--open-url", "terminal://nas/t7"], reply), self.station.EX_UNAVAILABLE)
            self.assertEqual(self.execs, [])
            self.assertEqual(self.shell_calls, [])
            self.assertNotIn("--plain", self.err.getvalue())

    def test_connection_is_only_requested_for_the_registered_route(self):
        for machines in [[], [dict(self.route, state="unreachable", via=False)],
                         [dict(self.route, state="needs_login")], [dict(self.route, target="other")]]:
            self.calls.clear()
            def reply(method, params):
                return {"machines": machines, "terminals": []}
            self.assertEqual(self.launch(["--connect", "--list-views"], reply), self.station.EX_UNAVAILABLE)
            self.assertEqual(self.calls, [("terminal.list", {})])

    def test_cold_connection_rechecks_the_route_without_registering_anything(self):
        for changed in [True, False]:
            self.calls.clear()
            def reply(method, params):
                if method == "machine.connect":
                    self.assertEqual(params, {"machine": "nas"})
                    return {}
                current = dict(self.route, state="unreachable" if len(self.calls) == 1 else "connected")
                if changed and len(self.calls) > 1:
                    current["target"] = "other"
                return {"machines": [current], "terminals": []}
            self.assertEqual(self.launch(["--connect", "--list-views"], reply),
                             self.station.EX_UNAVAILABLE if changed else 0)
            self.assertEqual([m for m, _ in self.calls], ["terminal.list", "machine.connect", "terminal.list"])

    def test_rescue_local_starts_plain_fish_without_contacting_the_core(self):
        result = self.launch(["--local", "--cwd", "/tmp/rescue folder"])
        self.assertIsInstance(result, ExecCaptured)
        self.assertEqual(result.binary, "fish")
        self.assertEqual(result.argv, ["fish"])
        self.assertEqual(result.chdir, mock.call("/tmp/rescue folder"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.shell_calls, [])

    def test_explicit_plain_rescue_keeps_ssh_and_avoids_native_registration(self):
        status = self.launch(["--plain", "--cwd", "/tmp/rescue folder"], plain_status=0)
        self.assertEqual(status, 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(len(self.shell_calls), 1)
        argv, env = self.shell_calls[0]
        self.assertIn("-tt", argv)
        self.assertIn("Hostname=100.65.85.114", argv)
        self.assertNotIn("--login", shlex.split(argv[-1]))
        self.assertNotIn("--interactive", shlex.split(argv[-1]))
        self.assertEqual(self.execs, [])

    def test_offline_native_connection_never_opens_a_plain_shell(self):
        def unavailable(method, params):
            raise self.station.Unavailable("unreachable", "NAS is offline")
        status = self.launch(reply=unavailable)
        self.assertIsInstance(status, int)
        self.assertNotEqual(status, 0)
        self.assertEqual(self.execs, [])
        self.assertTrue(all(m != "terminal.run" for m, _ in self.calls))

    def test_spawn_failure_identifies_the_requested_remote_directory(self):
        def reply(method, params):
            if method == "machine.list":
                return {"machines": [self.route]}
            raise self.station.Unavailable("spawn_failed", "cannot start fish: No such file or directory")
        status = self.launch(["--cwd", "/missing/NAS directory"], reply=reply)
        self.assertNotEqual(status, 0)
        self.assertIn("/missing/NAS directory", self.err.getvalue())
        self.assertEqual(self.execs, [])

    def test_failed_attach_keeps_the_created_nas_station_and_does_not_start_another(self):
        # The CLI's outer OSError handler reports failure; the creation is
        # deliberately not undone or replaced by another shell.
        with self.assertRaises(OSError):
            self.launch(exec_error=OSError("attach executable unavailable"))
        self.assertEqual(sum(m == "terminal.run" for m, _ in self.calls), 1)
        self.assertEqual(len(self.execs), 1)
        self.assertTrue(all(m not in ("terminal.kill", "terminal.remove", "server.restart", "machine.update")
                            for m, _ in self.calls), self.calls)

    def test_bad_remote_address_does_not_reach_an_exec(self):
        for address in ("other/t7", "nas/t7;echo unsafe", "nas/t7\nunsafe", ""):
            with self.subTest(address=address):
                self.calls.clear()
                def reply(method, params):
                    if method == "machine.list":
                        return {"machines": [self.route]}
                    return {"address": address}
                result = self.launch(reply=reply)
                self.assertIsInstance(result, int)
                self.assertNotEqual(result, 0)
                self.assertEqual(self.execs, [])

    def test_bad_user_address_or_cwd_is_rejected_before_machine_work(self):
        bad = (["--attach", "other/t7"], ["--attach", "t7;echo unsafe"],
               ["--attach", "t7\nunsafe"], ["--attach", "t7", "--cwd", "/tmp"],
               ["--reopen", "0", "7"], ["--reopen", "5", "7;bad"],
               ["--list-views", "5"], ["--list-views", "0", "12"], ["--list-views", "5", "7;bad"],
               ["--list-views", "5", "7", "5", "9"], ["--list-views", "--cwd", "/tmp"],
               ["--list-views", "--attach", "t1"],
               ["--reopen", "5", "7", "--cwd", "/tmp"], ["--reopen", "5", "7", "--attach", "t7"],
               ["--local", "--attach", "t7"], ["--cwd", "relative"], ["--cwd", "/tmp/a\nb"])
        for args in bad:
            with self.subTest(args=args):
                self.calls.clear()
                with self.assertRaises(SystemExit) as result:
                    self.launch(args)
                self.assertEqual(result.exception.code, 2)
                self.assertEqual(self.calls, [])

    def test_machine_dial_helper_accepts_only_the_pinned_connect_request(self):
        for args in ([], ["hc server start"], ["hc update"], [self.dt.UPSTREAM_CONNECT + " "],
                     [self.dt.UPSTREAM_CONNECT, "extra"], ["HC_SESSION=other " + self.dt.UPSTREAM_CONNECT]):
            with self.subTest(args=args), mock.patch.object(self.dt.os, "execvpe") as execute, \
                 mock.patch.object(self.dt.sys, "stderr", TTY()):
                result = self.dt.via_main(args)
                self.assertIsInstance(result, int)
                self.assertNotEqual(result, 0)
                execute.assert_not_called()
        def capture(binary, argv, env):
            raise ExecCaptured(binary, argv, env)
        with mock.patch.object(self.dt.os, "execvpe", side_effect=capture), \
             mock.patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(ExecCaptured) as result:
                self.dt.via_main([self.dt.UPSTREAM_CONNECT])
        self.assertEqual(result.exception.argv, self.dt.native_ssh_argv())


if __name__ == "__main__":
    unittest.main()
