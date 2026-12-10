from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from call_diarize.cli import parser


PROJECT = Path(__file__).resolve().parents[1]
LAUNCHER = PROJECT / "launcher.sh"


class LauncherRuntimeTests(unittest.TestCase):
    def launch(self, argv, default_backend="vibevoice", gufo_only=False, expected_status=0):
        original = LAUNCHER.read_bytes()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"
            package = project / "call_diarize"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("")
            (package / "cli.py").write_text(
                "import json,os,sys\n"
                "with open(os.environ['CALL_LAUNCHER_LOG'],'w') as f:\n"
                " json.dump({'argv':sys.argv[1:],'pythonpath':os.environ.get('PYTHONPATH'),"
                "'hook':os.environ.get('CALL_LAUNCHER_HOOK')},f)\n"
            )
            hook_root = root / "torch/nix-support"
            hook_root.mkdir(parents=True)
            (hook_root / "setup-hook").write_text(
                'printf hooked > "$CALL_LAUNCHER_HOOK_LOG"\nexport CALL_LAUNCHER_HOOK=1\n'
            )
            commands = root / "bin"
            commands.mkdir()
            uv = commands / "uv"
            uv.write_text(
                f"#!{shutil.which('bash')}\nset -eu\n"
                'printf uv > "$CALL_LAUNCHER_UV_LOG"\n'
                'mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
                'ln -s "$CALL_DIARIZE_PYTHON" "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
            )
            uv.chmod(0o755)
            env = dict(os.environ, PATH=str(commands) + os.pathsep + os.environ["PATH"],
                       XDG_STATE_HOME=str(root / "state"),
                       CALL_DIARIZE_ASR_BACKEND=default_backend,
                       CALL_DIARIZE_GUFO_ONLY="1" if gufo_only else "0",
                       CALL_DIARIZE_PROJECT=str(project), CALL_DIARIZE_PYTHON=sys.executable,
                       CALL_DIARIZE_PYTHONPATH=str(project), CALL_DIARIZE_TORCH_ROOT=str(root / "torch"),
                       CALL_DIARIZE_ENVIRONMENT_ID="test-environment",
                       CALL_LAUNCHER_LOG=str(root / "invocation.json"),
                       CALL_LAUNCHER_HOOK_LOG=str(root / "hook-used"),
                       CALL_LAUNCHER_UV_LOG=str(root / "uv-used"),
                       PYTHONPATH="/not-the-selected-project")
            completed = subprocess.run(["bash", str(LAUNCHER), *argv], env=env, check=False,
                                       cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(completed.returncode, expected_status, completed.stderr)
            result = (json.loads((root / "invocation.json").read_text())
                      if (root / "invocation.json").exists() else {"stderr": completed.stderr})
            result.update(uv_used=(root / "uv-used").exists(),
                          hook_used=(root / "hook-used").exists(),
                          state_created=(root / "state").exists(), project=str(project))
        self.assertEqual(LAUNCHER.read_bytes(), original)
        return result

    def test_explicit_gufo_skips_venv_state_and_torch_hook_for_both_option_forms(self):
        for argv in (["call", "--asr-backend", "gufo"], ["call", "--asr-backend=gufo"]):
            with self.subTest(argv=argv):
                result = self.launch(argv)
                self.assertFalse(result["uv_used"])
                self.assertFalse(result["hook_used"])
                self.assertFalse(result["state_created"])
                self.assertEqual(result["pythonpath"], result["project"])
                self.assertEqual(result["argv"], argv)
                self.assertEqual(parser().parse_args(argv).asr_backend, "gufo")

    def test_abbreviated_backend_options_are_rejected_before_selecting_a_different_runtime(self):
        for default, abbreviated in (("gufo", ["--asr-b=vibevoice"]),
                                     ("vibevoice", ["--asr-back", "gufo"])):
            with self.subTest(default=default, argv=abbreviated):
                with mock.patch.dict(os.environ, {"CALL_DIARIZE_ASR_BACKEND": default}):
                    with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                        parser().parse_args(["call", *abbreviated])
                self.assertEqual(raised.exception.code, 2)

    def test_legacy_default_still_materializes_and_sources_its_runtime(self):
        result = self.launch(["call"])
        self.assertTrue(result["uv_used"])
        self.assertTrue(result["hook_used"])
        self.assertTrue(result["state_created"])
        self.assertEqual(result["hook"], "1")
        self.assertIn("/not-the-selected-project", result["pythonpath"])

    def test_native_client_package_never_materializes_the_python_reference(self):
        result = self.launch(["call", "--asr-backend=vibevoice"], "gufo", gufo_only=True, expected_status=2)
        self.assertIn("reference package", result["stderr"])
        self.assertFalse(result["uv_used"])
        self.assertFalse(result["hook_used"])
        self.assertFalse(result["state_created"])
        result = self.launch(["call"], "gufo", gufo_only=True)
        self.assertFalse(result["uv_used"])
        self.assertFalse(result["hook_used"])

    def test_environment_default_and_final_explicit_override_agree(self):
        cases = [("gufo", ["--version"], False),
                 ("gufo", ["call", "--asr-backend=gufo", "--asr-backend", "vibevoice"], True),
                 ("vibevoice", ["call", "--asr-backend=vibevoice", "--asr-backend", "gufo"], False)]
        for backend, argv, legacy in cases:
            with self.subTest(backend=backend, argv=argv):
                result = self.launch(argv, backend)
                self.assertEqual(result["hook_used"], legacy)
                self.assertEqual(result["uv_used"], legacy)
                with mock.patch.dict(os.environ, {"CALL_DIARIZE_ASR_BACKEND": backend}):
                    if argv != ["--version"]:
                        expected = "vibevoice" if legacy else "gufo"
                        self.assertEqual(parser().parse_args(argv).asr_backend, expected)

    def test_sentinel_prevents_backend_like_directory_from_changing_runtime(self):
        for backend, literal, legacy in (("vibevoice", "--asr-backend=gufo", True),
                                         ("gufo", "--asr-backend=vibevoice", False)):
            with self.subTest(backend=backend):
                result = self.launch(["--", literal], backend)
                self.assertEqual(result["hook_used"], legacy)
                self.assertEqual(result["uv_used"], legacy)

    def test_real_cli_imports_need_no_torch_or_numpy(self):
        env = dict(os.environ, PYTHONPATH=str(PROJECT), PYTHONNOUSERSITE="1")
        subprocess.run(
            [sys.executable, "-c", "import call_diarize.cli,call_diarize.gufo,sys; "
             "assert 'torch' not in sys.modules; assert 'numpy' not in sys.modules"],
            env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )


if __name__ == "__main__":
    unittest.main()
