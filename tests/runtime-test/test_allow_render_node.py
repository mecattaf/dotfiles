"""Render-node-only isolation on a GPU host without KFD; no real GPU exposed.

Run the whole suite through the installed runtime-test. The existing GPU
fixture binds /dev/null at explicit device paths inside a second private /dev.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import unittest

from test_allow_gpu import RENDER, UNSET, fixture, run


PROBE = r"""
import os, pathlib, stat, sys
assert not pathlib.Path('/dev/kfd').exists(), 'render-only exposed KFD'
info = os.stat('/dev/dri/renderD128')
assert stat.S_ISCHR(info.st_mode)
assert info.st_rdev == os.stat('/dev/null').st_rdev, 'fixture is not /dev/null'
os.close(os.open('/dev/dri/renderD128', os.O_RDWR))
assert sorted(os.listdir('/dev/dri')) == ['renderD128'], 'extra GPU devices exposed'
assert pathlib.Path('/dev/kvm').exists() == (sys.argv[1] == 'kvm')
"""


@unittest.skipUnless(shutil.which("bwrap"), "bubblewrap is required")
class AllowRenderNode(unittest.TestCase):
    def test_only_selected_render_node_with_or_without_host_kfd(self):
        for kfd in (None, "char"):
            with self.subTest(kfd=kfd):
                p = fixture("--allow-render-node", RENDER, "--", sys.executable,
                            "-c", PROBE, "no-kvm", kfd=kfd)
                self.assertEqual(p.returncode, 0, p.stderr)

    def test_default_does_not_inherit_render_devices(self):
        p = fixture("--", sys.executable, "-c", (
            "from pathlib import Path; "
            "assert not Path('/dev/dri').exists(); "
            "assert not Path('/dev/kfd').exists()"
        ), kfd=None)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_kvm_combination_and_command_argv_in_both_orders(self):
        arguments = ["two words", "", "--allow-render-node", "/dev/dri/renderD129", "literal*"]
        probe = PROBE + "\nimport json; assert sys.argv[3:] == json.loads(sys.argv[2])\n"
        for flags in (["--allow-kvm", "--allow-render-node", RENDER],
                      ["--allow-render-node", RENDER, "--allow-kvm"]):
            for separator in ([], ["--"]):
                with self.subTest(flags=flags, separator=separator):
                    p = fixture(*flags, *separator, sys.executable, "-c", probe,
                                "kvm", json.dumps(arguments), *arguments, kfd=None, kvm=True)
                    self.assertEqual(p.returncode, 0, p.stderr)

    def test_invalid_paths_are_refused_before_command_runs(self):
        for path in ("/dev/dri", "/dev/dri/card0", "/dev/kfd", "renderD128",
                     "/tmp/renderD128", "/dev/dri/renderD", "/dev/dri/renderD-1",
                     "/dev/dri/renderD128/", "/dev/dri/renderD128/../renderD129",
                     "/dev/dri/renderD128\n"):
            with self.subTest(path=path):
                p = run("--allow-render-node", path, "--", "echo", "MUST_NOT_RUN")
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertIn("requires /dev/dri/renderD<number>", p.stderr)
                self.assertNotIn("MUST_NOT_RUN", p.stdout)

    def test_missing_wrong_type_and_symlink_nodes_refuse(self):
        for kind in (None, "regular", "symlink"):
            with self.subTest(kind=kind):
                p = fixture("--allow-render-node", RENDER, "--", "echo", "MUST_NOT_RUN",
                            kfd=None, render=kind)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn("read-write character device", p.stderr)
                self.assertIn(RENDER, p.stderr)
                self.assertNotIn("MUST_NOT_RUN", p.stdout)

    def test_gpu_flags_are_mutually_exclusive(self):
        for flags in (["--allow-render-node", RENDER, "--allow-gpu", RENDER],
                      ["--allow-gpu", RENDER, "--allow-render-node", RENDER]):
            with self.subTest(flags=flags):
                p = run(*flags, "--", "true")
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertIn("mutually exclusive", p.stderr)

    def test_only_one_node_and_a_command_are_required(self):
        for second in (RENDER, "/dev/dri/renderD129"):
            p = run("--allow-render-node", RENDER, "--allow-render-node", second, "--", "true")
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("only one render node", p.stderr)
        for arguments in (["--allow-render-node"], ["--allow-render-node", "--", "true"],
                          ["--allow-render-node", RENDER], ["--allow-render-node", RENDER, "--"]):
            with self.subTest(arguments=arguments):
                self.assertEqual(run(*arguments).returncode, 2)

    def test_help_distinguishes_render_only_from_amd_gpu(self):
        p = run("--help")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--allow-render-node", p.stdout)
        self.assertIn("without /dev/kfd", p.stdout)
        self.assertIn("--allow-gpu binds only /dev/kfd", p.stdout)

    def test_private_runtime_namespaces_and_environment_survive(self):
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        namespaces = [os.readlink(f"/proc/self/ns/{kind}") for kind in ("pid", "ipc")]
        with tempfile.TemporaryDirectory(prefix="runtime-render-socket-", dir=runtime) as root:
            path = str(Path(root) / "socket")
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(path)
                listener.listen(1)
                probe = r"""
import json, os, pathlib, shutil, socket, sys
runtime = pathlib.Path(os.environ['XDG_RUNTIME_DIR'])
assert runtime == pathlib.Path('/run/user') / str(os.getuid())
assert runtime.stat().st_mode & 0o777 == 0o700
assert list(runtime.iterdir()) == []
assert not pathlib.Path(sys.argv[1]).exists(), 'parent runtime socket is visible'
with socket.socket(socket.AF_UNIX) as connection:
    try:
        connection.connect(sys.argv[1])
    except FileNotFoundError:
        pass
    else:
        raise AssertionError('connected to parent runtime socket')
for kind, parent in zip(['pid', 'ipc'], json.loads(sys.argv[2])):
    assert os.readlink('/proc/self/ns/' + kind) != parent, kind + ' namespace shared'
assert all(name not in os.environ for name in json.loads(sys.argv[3]))
assert not pathlib.Path('/dev/kfd').exists()
assert sorted(os.listdir('/dev/dri')) == ['renderD128']
(runtime / 'disposable').mkdir()
(runtime / 'disposable' / 'file').write_text('private')
for child in runtime.iterdir():
    shutil.rmtree(child) if child.is_dir() else child.unlink()
"""
                environment = dict(os.environ, **{name: "live-sentinel" for name in UNSET})
                p = fixture("--allow-render-node", RENDER, "--", sys.executable, "-c", probe,
                            path, json.dumps(namespaces), json.dumps(UNSET), env=environment, kfd=None)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertTrue(Path(path).is_socket(), "parent socket was removed")
                with socket.socket(socket.AF_UNIX) as connection:
                    connection.connect(path)
                    accepted, _ = listener.accept()
                    accepted.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
