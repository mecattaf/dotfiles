"""Offline PS4 operator tests. Neither SSH nor a radio is used."""

import argparse
import importlib.util
import subprocess
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("remote", sys.argv.pop(1))
remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(remote)

CFG = dict(subnet="192.0.2.0/24", nas="192.0.2.1", ps4Linux="192.0.2.201", rootPath="/test")
MAC = "02:00:00:00:00:04"
BOOT = "368a459c-2a54-465c-9bb0-649102ce8191"
TOKEN = remote.digest(BOOT)


class TestRemote(unittest.TestCase):
    def test_remote_poweroff_guard(self):
        # Only shell functions in the fixture PATH can receive a power request.
        # The command under test runs as a complete script, with no SSH call.
        functions = r"""
hostname() { echo ps4-dummy; }
uname() { echo 6.15.4-crashnt-2; }
cat() {
    case "$1" in
      */vendor) echo 0x104d ;;
      */device) echo 0x909e ;;
      */boot_id) echo 368a459c-2a54-465c-9bb0-649102ce8191 ;;
      *) return 1 ;;
    esac
}
findmnt() {
    case "$3" in
      SOURCE) echo 192.0.2.1:/test ;;
      FSTYPE) echo nfs ;;
      *) return 1 ;;
    esac
}
grep() { test "$3" = /etc/os-release; }
systemctl() { test "$1" = is-system-running || test "$1" = is-active; }
sudo() { test "$*" = "-n systemctl poweroff" && echo REQUESTED; }
"""
        for token, root, ok in [
            ("check", "192.0.2.1:/test", True),
            (TOKEN, "192.0.2.1:/test", True),
            (TOKEN, "wrong-root", False),
            ("0" * 64, "192.0.2.1:/test", False),
        ]:
            with self.subTest(token=token, root=root):
                result = subprocess.run(
                    ["sh", "-se", "--", root, token],
                    input=functions + remote.CHECK, text=True, capture_output=True,
                )
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                self.assertEqual("REQUESTED" in result.stdout, ok and token == TOKEN)

    def test_lease(self):
        for addr in ("192.0.2.17", "192.0.2.90"):
            self.assertEqual(remote.sony_address(f"42 {MAC} {addr} * *", MAC, CFG, 41), addr)

    def test_refuse_bad_lease(self):
        valid = f"42 {MAC} 192.0.2.17"
        for leases in ("", valid.replace(MAC, "other"), f"{valid}\n{valid}",
                       f"41 {MAC} 192.0.2.17", f"42 {MAC} 198.51.100.1",
                       f"42 {MAC} 192.0.2.255", f"42 {MAC} 192.0.2.201",
                       f"42 {MAC} 192.0.2.1"):
            with self.subTest(leases=leases), self.assertRaises(ValueError):
                remote.sony_address(leases, MAC, CFG, 41)

    @patch.object(remote.Path, "read_text", side_effect=[MAC, f"0 {MAC} 192.0.2.17"])
    @patch.object(subprocess, "run")
    @patch.object(subprocess, "check_output", return_value=b'[{"lladdr":"wrong"}]')
    def test_reassigned(self, *_):
        with self.assertRaises(ValueError):
            remote.sony(CFG)

    @patch.object(subprocess, "run")
    def test_verified_session(self, ssh):
        ssh.return_value.stdout = BOOT + "\n"
        self.assertEqual(remote.linux(CFG), TOKEN)
        args = ssh.call_args.args[0]
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("ClearAllForwardings=yes", args)
        self.assertIn("ForwardAgent=no", args)
        self.assertIn("tom@192.0.2.201", args)
        self.assertEqual(args[-2:], ["192.0.2.1:/test", "check"])
        with self.assertRaises(ValueError):
            remote.linux(CFG, previous=TOKEN)
        self.assertEqual(remote.linux(CFG, previous="0" * 64), TOKEN)
        self.assertIn("ConnectionAttempts=180", ssh.call_args.args[0])
        self.assertEqual(ssh.call_args.args[0][-1], "check")

    @patch.object(subprocess, "run")
    def test_fail_closed(self, ssh):
        with self.assertRaises(argparse.ArgumentTypeError):
            remote.linux(CFG, poweroff="garbage")
        ssh.assert_not_called()
        for value in ("", "noise\n" + BOOT, "0" * 32):
            ssh.return_value.stdout = value
            with self.assertRaises(ValueError):
                remote.linux(CFG)
        ssh.side_effect = subprocess.CalledProcessError(255, "ssh")
        with self.assertRaises(subprocess.CalledProcessError):
            remote.linux(CFG)


if __name__ == "__main__":
    unittest.main()
