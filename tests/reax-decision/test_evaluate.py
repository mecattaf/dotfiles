import copy
import fcntl
import json
from pathlib import Path
import tempfile
import unittest

from evaluate import check_endpoint, digest, distribution, gpu_lock, summarize


QUESTION = {"type": "choice", "criteria": {"a": "A", "b": "B"}}
ANSWER = {"type": "choice", "choice": "a", "probabilities": {"a": 0.8, "b": 0.2}}


class EvidenceTests(unittest.TestCase):
    def test_controller_lock_can_be_inherited_without_unlocking_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gpu.lock"
            path.touch()
            with path.open("r+") as controller, path.open("r+") as competitor:
                fcntl.flock(controller, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with gpu_lock(controller.fileno(), path):
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(controller, fcntl.LOCK_UN)
                with gpu_lock(path=path):
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_different_lock_inode_and_busy_lock_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gpu.lock"
            other = Path(directory) / "other.lock"
            path.touch()
            other.touch()
            with other.open("r+") as wrong:
                with self.assertRaisesRegex(RuntimeError, "different file"):
                    with gpu_lock(wrong.fileno(), path):
                        self.fail("wrong lock was accepted")
            with path.open("r+") as owner:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    with gpu_lock(path=path):
                        self.fail("busy lock was accepted")

    def test_only_direct_loopback_benchmark_endpoints(self):
        check_endpoint("http://127.0.0.1:18800/v1/systemone")
        for endpoint in ("http://strix-coordinator:18800/v1/systemone",
                         "http://127.0.0.1:8731/v1/systemone",
                         "http://127.0.0.1:18800/upstream/d3-ultra/v1/systemone",
                         "http://user:pass@127.0.0.1:18800/v1/systemone"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                check_endpoint(endpoint)

    def test_missing_results_count_as_wrong(self):
        fixtures = [{"id": str(i), "request": {"questions": {"q": QUESTION}},
                     "expected": {"q": "a"}} for i in range(2)]
        rows = [{"id": "0", "request_sha256": digest(fixtures[0]["request"]),
                 "status": "ok", "latency_seconds": 1,
                 "response": {"answers": {"q": ANSWER}}}]
        result = summarize(fixtures, rows)
        self.assertEqual(result["accuracy_unanswered_wrong"], 0.5)
        self.assertEqual(result["answered_only_accuracy"], 1)
        self.assertEqual(result["failures"], [{"id": "1", "reason": "missing"}])

    def test_wrong_fixture_and_duplicate_results_rejected(self):
        fixture = {"id": "x", "request": {"questions": {"q": QUESTION}}, "expected": {}}
        row = {"id": "x", "request_sha256": "wrong"}
        with self.assertRaisesRegex(ValueError, "different request"):
            summarize([fixture], [row])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            summarize([fixture], [row, row])

    def test_invalid_probability_and_missing_options_rejected(self):
        for probs in ({"a": 1}, {"a": float("nan"), "b": 0.2},
                      {"a": -0.1, "b": 1.1}, {"a": 0.4, "b": 0.2}):
            with self.subTest(probs=probs), self.assertRaises(ValueError):
                distribution(QUESTION, dict(ANSWER, probabilities=probs))

    def test_reported_choice_and_score_are_checked(self):
        with self.assertRaises(ValueError):
            distribution(QUESTION, dict(ANSWER, choice="b"))
        q = {"type": "score", "criteria": ["low", "high"]}
        distribution(q, {"type": "score", "score": 0.75,
                         "probabilities": {"0": 0.25, "1": 0.75}})
        with self.assertRaises(ValueError):
            distribution(q, {"type": "score", "score": 1,
                             "probabilities": {"0": 0.25, "1": 0.75}})
        self.assertEqual(distribution({"type": "noul"}, {"type": "noul", "noul": 0.7})["true"], 0.7)

    def test_probability_tie_allows_native_choice(self):
        distribution(QUESTION, dict(ANSWER, choice="b", probabilities={"a": 0.5, "b": 0.5}))

    def test_option_order_is_retained_in_request_digest(self):
        reverse = copy.deepcopy(QUESTION)
        reverse["criteria"] = dict(reversed(list(reverse["criteria"].items())))
        self.assertNotEqual(digest(QUESTION), digest(reverse))

    def test_frozen_fixture_scope_and_history_hashes(self):
        fixtures = json.loads(Path(__file__).with_name("fixtures.json").read_text())["fixtures"]
        public = [f for f in fixtures if f["expected"]]
        self.assertEqual(len(public), 12)
        self.assertTrue(all(len(f["request"]["questions"]["q1"]["criteria"]) == 77 for f in public))
        # Independently retained qualification hashes use sorted-key canonicalization.
        import hashlib
        expected = {"code": "44bb490b51c5fdca4ae8f7b45e94595fa7537896b17beeeb7948b5e2fc8cc50d",
                    "billing": "4639d698d94fb30e49fc84196dd969a8f1bf0828b964b92dd8d986be4ed24ca5",
                    "long-summary": "6789f5a828d3ffa9ec85e15241de5960cc7118fb571a9128cc9e1f00c6c101af"}
        for fixture in fixtures:
            if fixture["group"] != "historical-appliance-regression":
                continue
            body = dict(fixture["request"], model="d3-ultra")
            canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(hashlib.sha256(canonical).hexdigest(), expected[fixture["id"].split(":")[1]])


if __name__ == "__main__":
    unittest.main()
