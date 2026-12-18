"""Argument/status boundary only; no SSH, Kitty or live editor input."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
loader = importlib.machinery.SourceFileLoader("native_nvim", str(ROOT / "home/dot_local/bin/nvim-remote"))
spec = importlib.util.spec_from_loader("native_nvim", loader)
launcher = importlib.util.module_from_spec(spec)
loader.exec_module(launcher)


class Launcher(unittest.TestCase):
    def test_fish_vi_finds_managed_launcher_without_home_bin_on_path(self):
        # A Herdr station inherits the service PATH. Fish imports the role,
        # but deliberately skips the Home Manager PATH for non-login shells.
        with tempfile.TemporaryDirectory(prefix="vi home ") as directory:
            home = Path(directory).resolve()
            shim = home / ".local/bin/nvim-remote"
            shim.parent.mkdir(parents=True)
            shim.write_text(f"#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n")
            shim.chmod(0o700)
            functions = ROOT / "home/dot_config/fish/functions"
            # Load the Fish function and deliberately omit its launcher
            # from command lookup. Keep the arguments intact across Fish.
            command = 'set fish_function_path $argv[1]; set PATH /nonexistent; vi $argv[2..]'
            for role in ("brain", "seat"):
                with self.subTest(role=role):
                    result = subprocess.run(
                        [shutil.which("fish"), "--no-config", "-c", command, functions, "a b.md", "+42"],
                        env={"HOME": str(home), "NVIM_REMOTE_ROLE": role},
                        cwd=home, capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout),
                                     ["--directory", str(home), "--", "a b.md", "+42"])

    def test_paths_remain_arguments(self):
        directory = "/tmp/it's a $(touch NEVER) `touch NEVER` directory"
        files = ["a b.md", "quote'file", "semi;colon", "[literal].md", "--", "-file"]
        data = launcher.request(directory, files)
        self.assertEqual(data["files"], files[:4] + ["-file"])
        argv = launcher.kitty_argv(directory, files)
        self.assertEqual(argv[-len(files):], files)
        self.assertEqual(argv[argv.index("--directory") + 1], directory)
        self.assertNotIn("--wait-for-child-to-exit", argv)
        self.assertIn("--response-timeout=10", argv)
        self.assertIn("--source-window=state:self", argv)
        self.assertIn("--type=os-window", argv)
        self.assertIn("--os-window-class=domicile-editor", argv[:argv.index("--")])
        self.assertNotIn("--hold", argv)
        start = argv.index("--") + 1
        self.assertEqual(argv[start:start + 7], ["kitten", "run-shell", "--shell=fish",
                                                 "--env=KITTY_HOLD=1", "--", "nvim-remote", "--ui"])
        self.assertIn("--cwd=~", argv)
        self.assertNotIn("--next-to=state:self", argv)

    def test_commands_and_unsupported_options(self):
        self.assertEqual(launcher.request("/tmp", ["+42", "-c", "set number", "a.md"]),
                         {"directory": "/tmp", "files": ["a.md"], "commands": ["42", "set number"]})
        for args in (["-c"], ["-u", "evil.lua"], ["-d", "a", "b"]):
            with self.assertRaises(ValueError):
                launcher.request("/tmp", args)

    def test_old_core_role_does_not_need_restart(self):
        for hostname, role in (("nas", "brain"), ("client", "seat"), ("strix-coordinator", "local")):
            with patch.object(launcher.socket, "gethostname", return_value=hostname):
                self.assertEqual(launcher.role({}), role)
        self.assertEqual(launcher.role({"NVIM_REMOTE_ROLE": "local"}), "local")

    def test_ordinary_seat_and_brain_launch_without_waiting_for_editor(self):
        for role in ("seat", "brain"):
            with self.subTest(role=role), patch.dict(launcher.os.environ,
                    {"NVIM_REMOTE_ROLE": role, "KITTY_LISTEN_ON": "stale-other-window"}, clear=True), \
                    patch.object(launcher.sys.stdin, "isatty", return_value=True), \
                    patch.object(launcher.sys.stdout, "isatty", return_value=True), \
                    patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "17\n")) as run, \
                    patch.object(launcher.os, "execvpe") as execute:
                self.assertEqual(launcher.main(["--directory", "/nas/project", "--", "file.md"]), 0)
                execute.assert_not_called()
                self.assertIn("--type=os-window", run.call_args.args[0])
                self.assertNotIn("KITTY_LISTEN_ON", run.call_args.kwargs["env"])

    def test_internal_ui_does_not_create_another_window(self):
        with patch.dict(launcher.os.environ, {"NVIM_REMOTE_ROLE": "seat"}, clear=True), \
                patch.object(launcher.subprocess, "run") as run, \
                patch.object(launcher.os, "execvpe") as execute:
            launcher.main(["--ui", "--directory", "/nas/project", "--", "file.md"])
            run.assert_not_called()
            execute.assert_called_once()
            self.assertEqual(execute.call_args.args[0], "nvim")


if __name__ == "__main__":
    unittest.main()
