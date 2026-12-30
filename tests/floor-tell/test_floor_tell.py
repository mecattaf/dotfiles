"""floor-tell against a stub hc and a stub notify-send. No core is contacted."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(os.environ.get("FLOOR_TELL_SCRIPT",
                             Path(__file__).resolve().parents[2] / "home/dot_local/bin/floor-tell"))

# `events` prints a prepared stream and ends. Each `connect` keeps its request
# and answers with the next prepared reply.
HC = """#!/bin/sh
case "$*" in
  "events --doc floor.threads --json") cat "$STUB/events" ;;
  connect)
    cat >>"$STUB/requests"
    n=$(wc -l <"$STUB/requests")
    cat "$STUB/reply$n" ;;
  *) echo "unexpected: hc $*" >&2; exit 2 ;;
esac
"""
# Like libnotify's notify-send, it expands backslash escapes in the body only.
NOTIFY = """#!/bin/sh
[ ! -e "$STUB/notify-fails" ] || exit 1
[ "$1" != -- ] || shift
printf '%s|%b\\n' "$1" "$2" >>"$STUB/told"
"""
SNAPSHOT = {"seq": 1, "terminals": []}
HEARTBEAT = {"jsonrpc": "2.0", "method": "heartbeat", "params": {"seq": 1}}
CHANGED = {"jsonrpc": "2.0", "method": "event",
           "params": {"seq": 2, "type": "doc", "data": {"name": "floor.threads", "version": 2}}}
MISSED = {"jsonrpc": "2.0", "method": "missed", "params": SNAPSHOT}


def thread(state="person/answer", rev="r1", **more):
    row = {"id": "T1", "title": "Pick a name", "state": state, "scheduled": False, "line": "Which one?", **more}
    return row if rev is None else {**row, "rev": rev}


def document(*threads, version=1):
    return {"version": version, "at": "2026-12-30T00:00:00Z", "threads": list(threads)}


class FloorTell(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for name, text in (("hc", HC), ("notify-send", NOTIFY)):
            stub = self.root / "bin" / name
            stub.parent.mkdir(exist_ok=True)
            stub.write_text(text)
            stub.chmod(0o755)
        self.seen = self.root / "state/floor-tell/seen"

    def run_replies(self, *replies, again=CHANGED, machine=None):
        """One run whose reads get these replies; returns what it notified."""
        for name in ("requests", "told"):
            (self.root / name).unlink(missing_ok=True)
        for n, reply in enumerate(replies, 1):
            (self.root / f"reply{n}").write_text(json.dumps(reply) + "\n")
        stream = [SNAPSHOT, HEARTBEAT] + [again, HEARTBEAT] * (len(replies) - 1)
        (self.root / "events").write_text(
            "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in stream))
        env = {"PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "STUB": str(self.root),
               "HOME": str(self.root / "home"), "XDG_STATE_HOME": str(self.root / "state")}
        if machine:
            env["FLOOR_TELL_MACHINE"] = machine
        self.result = subprocess.run([str(SCRIPT)], env=env, stdin=subprocess.DEVNULL,
                                     capture_output=True, text=True, timeout=60)
        # The stream always ends here, and that is always a failure.
        self.assertEqual(self.result.returncode, 1, self.result.stderr)
        self.requests = [json.loads(line) for line in (self.root / "requests").read_text().splitlines()]
        told = self.root / "told"
        return told.read_text().splitlines() if told.exists() else []

    def run_docs(self, *docs, **options):
        told = self.run_replies(*({"jsonrpc": "2.0", "id": 1, "result": {"value": d, "version": 7}}
                                  for d in docs), **options)
        self.assertEqual(len(self.requests), len(docs), "one read per line that is not a heartbeat")
        return told

    def test_new_key_is_told_once_across_events_and_runs(self):
        doc = document(thread())
        self.assertEqual(self.run_docs(doc, doc), ["Floor: person/answer Pick a name|Which one?"])
        self.assertEqual(self.run_docs(doc), [])

    def test_rev_decides_when_it_is_told_again(self):
        self.assertEqual(len(self.run_docs(document(thread()), document(thread(line="Reworded")))), 1)
        self.assertEqual(self.run_docs(document(thread(rev="r2", line="Which two?"))),
                         ["Floor: person/answer Pick a name|Which two?"])

    def test_without_rev_state_and_line_decide(self):
        told = self.run_docs(document(thread(rev=None)), document(thread(rev=None, title="Renamed")),
                             document(thread(rev=None, line="Which two?")),
                             document(thread(rev=None, line="Which two?", state="person/approve")))
        self.assertEqual(told, ["Floor: person/answer Pick a name|Which one?",
                                "Floor: person/answer Pick a name|Which two?",
                                "Floor: person/approve Pick a name|Which two?"])

    def test_other_states_are_not_told(self):
        states = ("person/review", "person/delivery", "working", "queued")
        self.assertEqual(self.run_docs(document(*(thread(s, id=s) for s in states))), [])
        self.assertEqual(self.seen.read_text(), "")

    def test_a_thread_that_stopped_waiting_is_forgotten(self):
        self.assertEqual(len(self.run_docs(document(thread()), document(thread("working")), document(thread()))), 2)
        self.run_docs(document())
        self.assertEqual(self.seen.read_text(), "")

    def test_another_version_or_no_document_changes_nothing(self):
        self.run_docs(document(thread()))
        before = self.seen.read_text()
        self.assertEqual(self.run_docs(document(thread(rev="r2"), version=2), None), [])
        self.assertEqual(self.seen.read_text(), before)

    def test_an_unreachable_brain_is_read_again_after_missed(self):
        away = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "nas is away"}}
        here = {"jsonrpc": "2.0", "id": 1, "result": {"value": document(thread()), "version": 7}}
        self.assertEqual(len(self.run_replies(away, here, again=MISSED)), 1)
        self.assertIn("nas is away", self.result.stderr)

    def test_request_names_the_machine_only_when_set(self):
        request = {"jsonrpc": "2.0", "id": 1, "method": "doc.get", "params": {"name": "floor.threads"}}
        self.run_docs(document())
        self.assertEqual(self.requests, [request])
        self.run_docs(document(), machine="nas")
        self.assertEqual(self.requests, [{**request, "params": {"name": "floor.threads", "on": "nas"}}])

    def test_text_is_shown_unchanged(self):
        odd = thread(title='a "b" $(c) \\n', line="-x 'y' `z`")
        self.assertEqual(self.run_docs(document(odd)), ['Floor: person/answer a "b" $(c) \\n|-x \'y\' `z`'])

    def test_backslashes_in_the_line_are_shown_not_expanded(self):
        odd = thread(line="C:\\temp or \\\\nas\\new?")
        self.assertEqual(self.run_docs(document(odd)), ["Floor: person/answer Pick a name|C:\\temp or \\\\nas\\new?"])

    def test_a_failed_notification_is_tried_again(self):
        doc = document(thread())
        (self.root / "notify-fails").touch()
        self.assertEqual(self.run_docs(doc), [])
        (self.root / "notify-fails").unlink()
        self.assertEqual(len(self.run_docs(doc)), 1)


if __name__ == "__main__":
    unittest.main()
