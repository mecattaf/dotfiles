"""Synthetic device fixtures; real XDNA execution requires the attended boot."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

from test_allow_gpu import RUNNER, UNSET, run

NPU = "/dev/accel/accel0"


def fixture(*argv, kind="char", gpu=False, env=None):
    # The suite itself runs through the installed runtime-test. These are
    # /dev/null mounts inside another private /dev, never real accelerators.
    with tempfile.TemporaryDirectory(prefix="runtime-npu-devices-") as root:
        regular = Path(root) / "regular"
        regular.write_text("not a character device")
        command = ["bwrap", "--die-with-parent", "--unshare-user", "--bind", "/", "/",
                   "--dev", "/dev", "--dir", "/dev/accel"]
        if kind == "char":
            command += ["--dev-bind", "/dev/null", NPU]
        elif kind == "regular":
            command += ["--bind", str(regular), NPU]
        elif kind == "symlink":
            command += ["--symlink", "/dev/null", NPU]
        elif kind is not None:
            raise ValueError(kind)
        command += ["--dev-bind", "/dev/null", "/dev/accel/accel1"]
        if gpu:
            command += ["--dev-bind", "/dev/null", "/dev/kfd", "--dir", "/dev/dri",
                        "--dev-bind", "/dev/null", "/dev/dri/renderD128"]
        return subprocess.run(command + ["--", RUNNER, *argv], env=env,
                              capture_output=True, text=True, timeout=15)


@unittest.skipUnless(shutil.which("bwrap"), "bubblewrap is required")
class AllowNpu(unittest.TestCase):
    def test_default_hides_accelerator_devices(self):
        p = fixture("--", sys.executable, "-c",
                    "from pathlib import Path; assert not Path('/dev/accel').exists()")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_only_selected_character_device_and_argv_are_kept(self):
        probe = """
import json, os, stat, sys
assert sorted(os.listdir('/dev/accel')) == ['accel0']
assert stat.S_ISCHR(os.stat('/dev/accel/accel0').st_mode)
assert os.stat('/dev/accel/accel0').st_rdev == os.stat('/dev/null').st_rdev
os.close(os.open('/dev/accel/accel0', os.O_RDWR))
assert sys.argv[2:] == json.loads(sys.argv[1])
"""
        args = ["two words", "", "--allow-npu", "/dev/accel/accel1", "literal*"]
        for separator in ([], ["--"]):
            p = fixture("--allow-npu", NPU, *separator, sys.executable,
                        "-c", probe, json.dumps(args), *args)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_invalid_paths_fail_before_command(self):
        for path in ("/dev/accel", "/dev/null", "/dev/dri/renderD128", "accel0",
                     "/tmp/accel0", "/dev/accel/accel", "/dev/accel/accel-1",
                     "/dev/accel/accel0/", "/dev/accel/accel0/../accel1",
                     "/dev/accel/accel0\n"):
            p = run("--allow-npu", path, "--", "echo", "MUST_NOT_RUN")
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertNotIn("MUST_NOT_RUN", p.stdout)

    def test_missing_regular_and_symlink_devices_fail(self):
        for kind in (None, "regular", "symlink"):
            p = fixture("--allow-npu", NPU, "--", "echo", "MUST_NOT_RUN", kind=kind)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn("read-write character device", p.stderr)
            self.assertNotIn("MUST_NOT_RUN", p.stdout)

    def test_duplicate_nodes_or_missing_arguments_fail(self):
        for args in (["--allow-npu"], ["--allow-npu", "--", "true"],
                     ["--allow-npu", NPU], ["--allow-npu", NPU, "--"],
                     ["--allow-npu", NPU, "--allow-npu", NPU, "--", "true"],
                     ["--allow-npu", NPU, "--allow-npu", "/dev/accel/accel1", "true"]):
            self.assertEqual(run(*args).returncode, 2)

    def test_existing_gpu_flag_combines_without_broadening_devices(self):
        probe = """
import os
assert sorted(os.listdir('/dev/accel')) == ['accel0']
assert sorted(os.listdir('/dev/dri')) == ['renderD128']
assert os.path.exists('/dev/kfd')
"""
        for flags in (["--allow-npu", NPU, "--allow-gpu", "/dev/dri/renderD128"],
                      ["--allow-gpu", "/dev/dri/renderD128", "--allow-npu", NPU]):
            p = fixture(*flags, "--", sys.executable, "-c", probe, gpu=True)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_private_runtime_namespaces_and_environment_survive(self):
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        namespaces = [os.readlink(f"/proc/self/ns/{kind}") for kind in ("pid", "ipc")]
        with tempfile.TemporaryDirectory(prefix="runtime-npu-socket-", dir=runtime) as root:
            path = str(Path(root) / "socket")
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(path)
                probe = """
import json, os, pathlib, shutil, sys
runtime = pathlib.Path(os.environ['XDG_RUNTIME_DIR'])
assert runtime == pathlib.Path('/run/user') / str(os.getuid())
assert runtime.stat().st_mode & 0o777 == 0o700
assert list(runtime.iterdir()) == []
assert not pathlib.Path(sys.argv[1]).exists()
for kind, parent in zip(['pid', 'ipc'], json.loads(sys.argv[2])):
    assert os.readlink('/proc/self/ns/' + kind) != parent
assert all(name not in os.environ for name in json.loads(sys.argv[3]))
assert sorted(os.listdir('/dev/accel')) == ['accel0']
assert not pathlib.Path('/dev/dri').exists()
(runtime / 'disposable').mkdir()
shutil.rmtree(runtime / 'disposable')
"""
                environment = dict(os.environ, **{name: "live-sentinel" for name in UNSET})
                p = fixture("--allow-npu", NPU, "--", sys.executable, "-c", probe,
                            path, json.dumps(namespaces), json.dumps(UNSET), env=environment)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertTrue(Path(path).is_socket(), "parent socket was removed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
