"""Check the launcher's exact peer identity and Domicile's URL route."""
from pathlib import Path
import os
import runpy
import socket
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Routes(unittest.TestCase):
    def test_internal_addresses_reach_the_native_launcher(self):
        route = runpy.run_path(str(ROOT / "home/dot_local/bin/domicile-route"))["command"]
        for url in ["domicile://settings", "domicile://settings/shortcuts", "domicile://history"]:
            self.assertEqual(route(["open", url], "real"), ["real", "open", url])
        for url in ["https://example.com", "/tmp/file", "file:///tmp/file"]:
            self.assertEqual(route(["open", url], "real"),
                             [str(Path.home()/".local/bin/desktop-open"), url])

    def test_recovery_only_accepts_the_installed_launchers(self):
        selected = runpy.run_path(str(ROOT / "modules/domicile-session/recover.py"))["selected"]
        with tempfile.TemporaryDirectory() as temp, socket.socket(socket.AF_UNIX) as server:
            path = str(Path(temp) / "test.sock")
            server.bind(path)
            server.listen(4)
            with self.assertRaisesRegex(RuntimeError, "not this installation"):
                selected(path)
            for name in ["DOMICILE", "ROUTED"]:
                previous = selected.__globals__[name]
                selected.__globals__[name] = os.readlink("/proc/self/exe")
                try:
                    client, pid, pidfd = selected(path)
                    client.close()
                    os.close(pidfd)
                    self.assertEqual(pid, os.getpid())
                finally:
                    selected.__globals__[name] = previous
