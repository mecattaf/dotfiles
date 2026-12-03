"""Run with runtime-test -- python3 tests/navidrome-scan/test_scan.py -v.

FISH may select another installed Fish. No server, real credential, or sleep
is used: the complete standalone function runs against private canned tools.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[2] / "home/dot_config/fish/functions/navidrome-scan.fish"
FISH = os.environ.get("FISH", shutil.which("fish"))
DONE = {"subsonic-response": {"status": "ok", "scanStatus": {"scanning": False, "count": 123}}}
START = {"subsonic-response": {"status": "ok"}}
FAILED = {"subsonic-response": {"status": "failed", "error": {"code": 40, "message": "fixture error"}}}


class Scan(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(FISH, "fish is required")
        self.temp = tempfile.TemporaryDirectory(prefix="navidrome-scan-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        tools = self.root / "bin"
        tools.mkdir()
        credentials = self.root / "credentials"
        credentials.write_text("NAVIDROME_USER=fixture+user\nNAVIDROME_PASSWORD=dummy&a=b+?\n")
        # Inspect/source the whole standalone function, never an unbounded range.
        source = SOURCE.read_text()
        self.assertEqual(source.count("/run/agenix/navidrome-credentials"), 1)
        self.function = self.root / "navidrome-scan.fish"
        self.function.write_text(source.replace("/run/agenix/navidrome-credentials", str(credentials)))
        curl = tools / "curl"
        curl.write_text("#!" + sys.executable + "\n" + '''
import json, os, pathlib, sys
from urllib.parse import urlsplit
root = pathlib.Path(os.environ["SCAN_FIXTURE"])
log = root / "requests.jsonl"
calls = log.read_text().splitlines() if log.exists() else []
with log.open("a") as out:
    out.write(json.dumps(sys.argv[1:]) + "\\n")
responses = json.loads((root / "responses.json").read_text())
if len(calls) >= len(responses):
    sys.exit("unexpected extra request")
method, body, code = responses[len(calls)]
url = next(arg for arg in sys.argv[1:] if arg.startswith("http://fixture.invalid"))
if urlsplit(url).path != "/rest/" + method:
    sys.exit("unexpected request method")
print(body)
sys.exit(code)
''')
        curl.chmod(0o700)
        sleep = tools / "sleep"
        sleep.write_text("#!" + sys.executable + "\n" + '''
import os, pathlib
with (pathlib.Path(os.environ["SCAN_FIXTURE"]) / "sleeps").open("a") as out:
    out.write("sleep\\n")
''')
        sleep.chmod(0o700)
        self.env = dict(os.environ, HOME=str(self.root), SCAN_FIXTURE=str(self.root),
                        NAVIDROME_URL="http://fixture.invalid", PATH=str(tools) + ":" + os.environ["PATH"])

    def run_scan(self, responses, args=()):
        encoded = [(method, json.dumps(body) if not isinstance(body, str) else body, code)
                   for method, body, code in responses]
        (self.root / "responses.json").write_text(json.dumps(encoded))
        result = subprocess.run([FISH, "--no-config", "-c",
                                 "source $argv[1]; navidrome-scan $argv[2..-1]",
                                 str(self.function), *args], env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.requests = [json.loads(line) for line in (self.root / "requests.jsonl").read_text().splitlines()]
        self.assertEqual(len(self.requests), len(responses), result.stderr)
        return result

    def assert_failed(self, responses):
        result = self.run_scan(responses)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("Scan complete", result.stdout)
        self.assertIn("navidrome-scan:", result.stderr)

    def test_completion_and_full_scan_keep_the_cli_contract(self):
        result = self.run_scan([("startScan", START, 0), ("getScanStatus", DONE, 0)], ("--full",))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Requesting full scan", result.stdout)
        self.assertIn("Scan complete — 123 tracks indexed.", result.stdout)
        # Preserve parameter boundaries for credentials containing URL syntax;
        # curl owns their encoding instead of shell query-string concatenation.
        self.assertIn("fullScan=true", self.requests[0])
        self.assertIn("u=fixture+user", self.requests[0])
        self.assertIn("p=dummy&a=b+?", self.requests[0])
        self.assertIn("--data-urlencode", self.requests[0])

    def test_pretty_running_response_is_polled_until_completion(self):
        active = {"subsonic-response": {"status": "ok", "scanStatus": {"scanning": True, "count": 42}}}
        result = self.run_scan([("startScan", START, 0),
                                ("getScanStatus", json.dumps(active, indent=2), 0),
                                ("getScanStatus", DONE, 0)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("scanning... 42 tracks so far", result.stdout)
        self.assertEqual(result.stdout.count("Scan complete"), 1)
        self.assertEqual((self.root / "sleeps").read_text(), "sleep\n")

    def test_quick_scan_can_complete_with_zero_tracks(self):
        empty = {"subsonic-response": {"status": "ok", "scanStatus": {"scanning": False, "count": 0}}}
        result = self.run_scan([("startScan", START, 0), ("getScanStatus", empty, 0)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Requesting quick scan", result.stdout)
        self.assertIn("Scan complete — 0 tracks indexed.", result.stdout)
        self.assertIn("fullScan=false", self.requests[0])

    def test_timeout_and_http_failure_during_start_or_status(self):
        for code in (28, 22):
            for method in ("startScan", "getScanStatus"):
                with self.subTest(code=code, method=method):
                    # A fresh fixture gives each branch its own request log.
                    (self.root / "requests.jsonl").unlink(missing_ok=True)
                    responses = [] if method == "startScan" else [("startScan", START, 0)]
                    self.assert_failed(responses + [(method, "", code)])

    def test_api_failure_during_start_or_status(self):
        self.assert_failed([("startScan", FAILED, 0)])
        (self.root / "requests.jsonl").unlink()
        self.assert_failed([("startScan", START, 0), ("getScanStatus", FAILED, 0)])

    def test_invalid_json_during_start_or_status(self):
        self.assert_failed([("startScan", "<html>not json</html>", 0)])
        (self.root / "requests.jsonl").unlink()
        self.assert_failed([("startScan", START, 0), ("getScanStatus", "", 0)])

    def test_missing_or_invalid_scan_fields_never_mean_completed(self):
        for scan_status in ({}, {"scanning": "false", "count": 123},
                            {"scanning": False}, {"scanning": False, "count": None},
                            {"scanning": False, "count": -1}):
            with self.subTest(scan_status=scan_status):
                (self.root / "requests.jsonl").unlink(missing_ok=True)
                body = {"subsonic-response": {"status": "ok", "scanStatus": scan_status}}
                self.assert_failed([("startScan", START, 0), ("getScanStatus", body, 0)])

    def test_completed_scan_with_reported_error_is_not_success(self):
        body = {"subsonic-response": {"status": "ok", "scanStatus": {
            "scanning": False, "count": 123, "error": "fixture scanner error"}}}
        self.assert_failed([("startScan", START, 0), ("getScanStatus", body, 0)])


if __name__ == "__main__":
    if Path("/proc/1/comm").read_text().strip() != "bwrap":
        sys.exit("Run through runtime-test; this suite sources a shell function.")
    if Path(f"/run/user/{os.getuid()}/systemd/private").exists():
        sys.exit("Refusing access to a live user-manager socket.")
    print(subprocess.check_output([FISH, "--version"], text=True).strip(), flush=True)
    unittest.main()
