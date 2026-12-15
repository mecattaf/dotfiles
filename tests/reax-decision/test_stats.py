#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stats


class Stats(unittest.TestCase):
    def test_wilson_known_value(self):
        lo, hi = stats.wilson(9, 1538)
        self.assertAlmostEqual(lo, 0.0031, places=3)
        self.assertAlmostEqual(hi, 0.0111, places=3)
        self.assertEqual(stats.wilson(0, 0), [None, None])

    def test_merge_partial_coverage(self):
        q = {"q1": {"type": "choice", "criteria": {"a": "x", "b": "y"}}}
        with tempfile.TemporaryDirectory() as d:
            req = os.path.join(d, "r.jsonl")
            open(req, "w").write(json.dumps({"id": "r1", "request": {"questions": q}}) + "\n")
            def member(part, pa):
                p = os.path.join(d, part + ".jsonl")
                open(p, "w").write(json.dumps({"id": "r1", "response": {"answers": {"q1": {"type": "choice", "choice": "a"}},
                    "provenance": {"part_probabilities": {part: {"q1": {"a": pa, "b": 1 - pa}}}}}}) + "\n")
                return p
            out = os.path.join(d, "o.jsonl")
            n = stats.merge(req, {"utopia": member("utopia", 0.8), "d3u": member("d3u", 0.4)}, out)
            self.assertEqual(n, (1, 0, 0))
            row = json.loads(open(out).read())
            self.assertAlmostEqual(row["response"]["answers"]["q1"]["probabilities"]["a"], 0.6)


if __name__ == "__main__":
    unittest.main()
