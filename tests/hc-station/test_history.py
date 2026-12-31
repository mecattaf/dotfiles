"""hc-history against a stub hc, kitten and notify-send. No core or Kitty is contacted."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BIN = Path(os.environ.get("DOTFILES_BIN", Path(__file__).resolve().parents[2] / "home/dot_local/bin"))
SCRIPT = BIN / "hc-history"

PROMPT = "a conversation about Showing detailed transcript\n\n> draft\n────\n  auto mode on\n"
TRANSCRIPT = "the conversation\n────\n  Showing detailed transcript · ctrl+o to toggle\n\n"

# State is in files beside the stubs: get.json, screen.txt, and transcript.txt,
# which replaces the screen on ctrl+o when it exists.
FAKE = r'''
import json, sys
from pathlib import Path
here = Path(sys.argv[0]).resolve().parent
name, args = Path(sys.argv[0]).name, sys.argv[1:]
call = {"program": name, "argv": args}
if args[:2] == ["@", "launch"]:
    call["text"] = Path(args[-1]).read_text()
    call["mode"] = oct(Path(args[-1]).stat().st_mode & 0o777)
with open(here / "calls.jsonl", "a") as out:
    out.write(json.dumps(call) + "\n")
if args[:2] == ["@", "launch"]:
    sys.exit(int((here / "launch-fails").exists()))
if args[:2] == ["@", "ls"]:
    print((here / "kitten-ls.json").read_text())
elif args[:1] == ["get"]:
    print((here / "get.json").read_text())
elif args[:1] == ["read"]:
    print("".join(f"line {n}\n" for n in range(1, 6001)) if "--lines" in args else (here / "screen.txt").read_text())
elif args[:1] == ["keys"] and args[-1] == "ctrl+o" and (here / "transcript.txt").exists():
    (here / "screen.txt").write_text((here / "transcript.txt").read_text())
'''


class History(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="history")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.root / "run").mkdir()
        for name in ("hc", "kitten", "notify-send"):
            path = self.bin / name
            path.write_text("#!" + sys.executable + "\n" + FAKE)
            path.chmod(0o755)
        (self.bin / "screen.txt").write_text(PROMPT)

    def station(self, status, alternate=False, user_vars={"hc_addr": "t7"}):
        window = {"id": 7, "pid": 123, "in_alternate_screen": alternate, "user_vars": user_vars}
        (self.bin / "kitten-ls.json").write_text(json.dumps([{"id": 1, "tabs": [{"id": 1, "windows": [window]}]}]))
        (self.bin / "get.json").write_text(json.dumps({"address": "nas/t7", "status": status}))

    def run_history(self, *args):
        env = {"PATH": f"{self.bin}:{os.environ.get('PATH', '')}", "HOME": str(self.root),
               "HC_BIN": str(self.bin / "hc"), "XDG_RUNTIME_DIR": str(self.root / "run"),
               "HC_SOCKET": "/nonexistent/private-core.sock"}
        return subprocess.run([sys.executable, str(SCRIPT), *(args or ("7",))], env=env,
                              capture_output=True, text=True, timeout=30)

    def calls(self, program, verb=None):
        path = self.bin / "calls.jsonl"
        lines = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [call for call in lines if call["program"] == program and (verb is None or verb in call["argv"][:2])]

    def keys(self):
        return [call["argv"][1:] for call in self.calls("hc", "keys")]

    def assert_refused(self, result, why):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(why, result.stderr)
        notes = self.calls("notify-send")
        self.assertEqual(len(notes), 1)
        self.assertIn(why, notes[0]["argv"][-1])

    def test_claude_opens_the_transcript_then_neovim(self):
        self.station({"app": "claude-code", "state": "working"}, alternate=True)
        (self.bin / "transcript.txt").write_text(TRANSCRIPT)
        result = self.run_history()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.keys(), [["nas/t7", "ctrl+o"], ["nas/t7", "v"]])
        self.assertEqual(self.calls("kitten", "launch"), [])
        self.assertFalse([call for call in self.calls("hc", "read") if "--lines" in call["argv"]])

    def test_claude_already_in_the_transcript_gets_only_v(self):
        self.station({"app": "claude-code", "state": "idle"}, alternate=True)
        (self.bin / "screen.txt").write_text(TRANSCRIPT)
        result = self.run_history()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.keys(), [["nas/t7", "v"]])

    def test_claude_without_the_marker_never_gets_v(self):
        # The words are in the conversation, but not in the footer.
        self.station({"app": "claude-code", "state": "idle"}, alternate=True)
        self.assert_refused(self.run_history(), "did not appear")
        self.assertEqual(self.keys(), [["nas/t7", "ctrl+o"]])

    def test_a_blocked_claude_gets_no_key(self):
        self.station({"app": "claude-code", "kind": "permission", "state": "blocked"}, alternate=True)
        self.assert_refused(self.run_history(), "waiting for an answer")
        self.assertEqual(self.keys(), [])

    def test_a_shell_opens_everything_hc_holds_in_an_overlay(self):
        self.station(None)
        result = self.run_history()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.keys(), [])
        launch, = self.calls("kitten", "launch")
        self.assertEqual(launch["argv"][2:7], ["--type=overlay", "--match", "window_id:7", "--next-to", "id:7"])
        self.assertTrue(launch["text"].startswith("line 1\n") and "line 6000\n" in launch["text"])
        self.assertEqual(launch["mode"], "0o600")
        self.assertEqual(self.calls("notify-send"), [])

    def test_the_overlay_hands_the_text_to_neovim_and_leaves_no_file(self):
        self.station(None)
        self.run_history()
        nvim = self.bin / "nvim"
        nvim.write_text('#!/bin/sh\necho "$*"\ncat\n')
        nvim.chmod(0o755)
        words = self.calls("kitten", "launch")[0]["argv"]
        shown = subprocess.run(words[words.index("sh"):], capture_output=True, text=True, timeout=10,
                               env={"PATH": f"{self.bin}:{os.environ.get('PATH', '')}"})
        self.assertTrue(shown.stdout.startswith("-R -\nline 1\n"), shown.stdout[:80] + shown.stderr)
        self.assertEqual(list((self.root / "run").iterdir()), [])

    def test_a_failed_overlay_leaves_no_file(self):
        self.station(None)
        (self.bin / "launch-fails").write_text("")
        self.assert_refused(self.run_history(), "did not open the overlay")
        self.assertEqual(list((self.root / "run").iterdir()), [])

    def test_another_full_screen_program_gets_nothing(self):
        for status in (None, {"app": "codex", "state": "idle"}):
            with self.subTest(status=status):
                (self.bin / "calls.jsonl").unlink(missing_ok=True)
                self.station(status, alternate=True)
                self.assert_refused(self.run_history(), "full-screen program")
                self.assertEqual(self.keys(), [])
                self.assertEqual(self.calls("hc", "read"), [])
                self.assertEqual(self.calls("kitten", "launch"), [])

    def test_a_window_without_hc_addr_is_left_alone(self):
        self.station(None, user_vars={})
        self.assert_refused(self.run_history(), "not a NAS terminal")
        self.assertEqual(self.calls("hc"), [])

    def test_bad_arguments(self):
        for args in (("abc",), ("7", "8")):
            self.assertEqual(self.run_history(*args).returncode, 2, args)
        self.assertEqual(self.calls("kitten"), [])


if __name__ == "__main__":
    unittest.main()
