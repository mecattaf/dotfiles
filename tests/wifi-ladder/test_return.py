"""Drive `wifi-ladder return` with stubbed nmcli, ping, dig and a fake clock.

LADDER names hosts/client/wifi-ladder.sh. Nothing here touches a real network.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

# The Nix sandbox has no /usr/bin/env.
BASH = shutil.which("bash")

STUBS = {
    # The clock moves only when the script sleeps.
    "date": 'cat "$T/clock"\n',
    "sleep": 'n=$(($(cat "$T/clock") + $1)); echo "$n" > "$T/clock"\n'
    'echo "sleep $1" >> "$T/log"\n'
    '[ "$n" -lt "$(cat "$T/end")" ] || kill -TERM "$(cat "$T/pid")"\n',
    "flock": "exit 0\n",
    "ping": '[ "$(cat "$T/clock")" -ge "$(cat "$T/nas-from")" ]\n',
    "dig": 'echo ";; status: NOERROR, id: 1"\n',
    "nmcli": 'case "$*" in\n'
    '  "-g GENERAL.STATE "*) echo "100 (connected)" ;;\n'
    '  "-g GENERAL.CONNECTION "*) cat "$T/active" ;;\n'
    '  "-g 802-11-wireless.ssid "*) echo thomas-6ghz ;;\n'
    '  *"wifi list"*) [ "$(cat "$T/clock")" -lt "$(cat "$T/ssid-from")" ] || echo thomas-6ghz ;;\n'
    '  *"connection up "*)\n'
    '    echo "up $5 at $(cat "$T/clock")" >> "$T/log"\n'
    '    [ "$5" != thomas-6ghz ] || [ ! -e "$T/refuse" ] || exit 4\n'
    '    echo "$5" > "$T/active" ;;\n'
    "esac\n",
}


class ReturnLoop(unittest.TestCase):
    def run_loop(self, *, state=(), nas_from=1000, ssid_from=1000, end=5000, refuse=False):
        """Start on the Freebox at clock 1000. Return the (rung, seconds) moves."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bin").mkdir()
            for name, body in STUBS.items():
                path = root / "bin" / name
                path.write_text(f"#!{BASH}\n" + body)
                path.chmod(0o700)
            for name, value in {
                "clock": 1000,
                "end": end,
                "active": "Freebox-AB3ACE",
                "nas-from": nas_from,
                "ssid-from": ssid_from,
                "log": "",
            }.items():
                (root / name).write_text(f"{value}\n" if value != "" else "")
            if refuse:
                (root / "refuse").touch()
            (root / "state").mkdir()
            for name, value in dict(state).items():
                (root / "state" / name).write_text(f"{value}\n")
            source = Path(os.environ["LADDER"]).read_text()
            self.assertIn("STATE=/run/wifi-ladder\n", source)
            script = 'set -euo pipefail\necho $$ > "$T/pid"\n' + source.replace(
                "STATE=/run/wifi-ladder\n", 'STATE="$T/state"\n'
            )
            result = subprocess.run(
                ["bash", "-c", script, "wifi-ladder", "return"],
                env={**os.environ, "T": directory, "PATH": f"{root}/bin:{os.environ['PATH']}"},
                text=True,
                capture_output=True,
                timeout=60,
            )
            self.assertIn(result.returncode, (0, -15), result.stderr)
            log = (root / "log").read_text().splitlines()
            moves = [line.split() for line in log if line.startswith("up ")]
            return [(m[1], int(m[3]) - 1000) for m in moves], log

    def test_boot_goes_up_on_the_first_healthy_probe(self):
        moves, _ = self.run_loop()
        self.assertEqual(moves, [("thomas-6ghz", 0)])

    def test_boot_waits_only_for_the_network_to_appear(self):
        moves, log = self.run_loop(ssid_from=1012)
        self.assertEqual(moves, [("thomas-6ghz", 15)])
        self.assertEqual(set(log[:3]), {"sleep 5"})

    def test_a_step_down_keeps_the_slow_careful_return(self):
        moves, _ = self.run_loop(state={"stepped-down": 990})
        self.assertEqual(moves, [("thomas-6ghz", 120)])

    def test_a_recent_return_keeps_the_doubled_wait(self):
        moves, _ = self.run_loop(state={"returned": 900, "backoff": 240})
        self.assertEqual(moves, [("thomas-6ghz", 480)])

    def test_quick_probes_end_when_the_nas_stays_away(self):
        moves, log = self.run_loop(nas_from=2000)
        self.assertEqual(log.count("sleep 5"), 60)
        self.assertEqual([m[0] for m in moves], ["thomas-6ghz"])
        self.assertGreaterEqual(moves[0][1], 1000 + 120)

    def test_a_refused_step_up_backs_off(self):
        moves, log = self.run_loop(refuse=True, end=1400)
        self.assertEqual(moves[:2], [("thomas-6ghz", 0), ("Freebox-AB3ACE", 0)])
        self.assertNotIn("sleep 5", log)
        self.assertGreaterEqual(moves[2][1], 120)


if __name__ == "__main__":
    unittest.main()
