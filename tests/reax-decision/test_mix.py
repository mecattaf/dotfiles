# SPDX-License-Identifier: MIT
import json, math, os, subprocess, sys, tempfile, unittest, gzip
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mix

PROBE = os.environ.get("REAX_CORE_PROBE", "/tmp/reax-gufo-native/build-ninja/reax_core_probe")
Q = {"c": {"type": "choice", "criteria": {"b": "x", "a": "y"}}, "s": {"type": "score", "criteria": ["0", "1", "2"]},
     "n": {"type": "noul"}}


def parts_full():
    return {"utopia": {"c": {"b": .6, "a": .4}, "s": {"0": .2, "1": .3, "2": .5}, "n": {"false": .9, "true": .1}},
            "karpo": {"c": {"b": .2, "a": .8}, "s": {"0": .1, "1": .1, "2": .8}, "n": {"false": .5, "true": .5}},
            "d3u": {"c": {"b": .4, "a": .6}, "s": {"0": .3, "1": .3, "2": .4}, "n": {"false": .1, "true": .9}}}


class PortTests(unittest.TestCase):
    def test_equal_weights(self):
        a = mix.mix_python(Q, parts_full(), {"utopia": 1, "karpo": 1, "d3u": 1})
        self.assertAlmostEqual(a["c"]["probabilities"]["a"], 0.6, 12)
        self.assertEqual(a["c"]["choice"], "a")
        self.assertAlmostEqual(a["s"]["score"], (0.2 + 0.1 + 0.3) / 3 * 0 + (0.3 + 0.1 + 0.3) / 3 + 2 * (0.5 + 0.8 + 0.4) / 3, 12)
        self.assertAlmostEqual(a["n"]["noul"], 0.5, 12)

    def test_partial_coverage_renormalizes(self):
        p = parts_full()
        del p["karpo"]
        w = mix.renormalized_weights({"utopia": 1, "karpo": 1, "d3u": 1}, set(p))
        self.assertEqual(set(w), {"utopia", "d3u"})
        self.assertAlmostEqual(w["utopia"], 0.5)
        a = mix.mix_python(Q, p, {"utopia": 1, "karpo": 1, "d3u": 1})
        self.assertAlmostEqual(a["c"]["probabilities"]["b"], 0.5, 12)

    def test_no_parts_refused(self):
        with self.assertRaises(ValueError):
            mix.renormalized_weights({"utopia": 1}, set())

    def test_lexical_tie(self):
        q = {"c": {"type": "choice", "criteria": {"z": "", "a": ""}}}
        a = mix.mix_python(q, {"utopia": {"c": {"z": .5, "a": .5}}}, {"utopia": 1})
        self.assertEqual(a["c"]["choice"], "a")

    def test_bad_distribution(self):
        with self.assertRaises(ValueError):
            mix.mix_python(Q, {"utopia": {"c": {"b": .1, "a": .1}, "s": {"0": 1, "1": 0, "2": 0}, "n": {"false": 1, "true": 0}}}, {"utopia": 1})

    def test_diff_answers_flags_choice_and_probability(self):
        e = {"q": {"type": "choice", "choice": "a", "probabilities": {"a": .6, "b": .4}}}
        g = {"q": {"type": "choice", "choice": "b", "probabilities": {"a": .6, "b": .4 + 1e-6}}}
        w, errs = mix.diff_answers(e, g)
        self.assertEqual(len(errs), 2)


@unittest.skipUnless(os.access(PROBE, os.X_OK), "reax_core_probe not available here (run on compute)")
class NativeTests(unittest.TestCase):
    def test_differential_160(self):
        r = mix.differential(PROBE)
        self.assertTrue(r["pass"]); self.assertLess(r["python_vs_native_max_abs_error"], 1e-12)

    def test_replay_small(self):
        rows = []
        for i, drop in enumerate([None, "karpo", None]):
            pp = parts_full()
            w = {"utopia": 1, "karpo": 1, "d3u": 1}
            if drop: del pp[drop]
            wu = mix.renormalized_weights(w, set(pp))
            ans = mix.mix_python(Q, pp, w)
            rows.append({"run_id": str(i), "dataset": "t", "status": "ok", "payload": {"state": {}, "questions": Q},
                         "response": {"answers": ans},
                         "raw_output": {"part_probabilities": pp, "weights_used": wu, "weights_config": w,
                                        "coverage": "partial" if drop else "all"}})
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.jsonl.gz")
            with gzip.open(p, "wt") as f:
                for r in rows: f.write(json.dumps(r) + "\n")
            res = mix.replay(p, PROBE, None, progress=False)
        self.assertEqual(res["rows"], 3); self.assertEqual(res["mismatch_rows"], 0); self.assertEqual(res["partial_rows"], 1)

    def test_replay_detects_mismatch(self):
        pp = parts_full(); w = {"utopia": 1, "karpo": 1, "d3u": 1}
        ans = mix.mix_python(Q, pp, w)
        ans["c"]["choice"] = "b"
        r = {"run_id": "x", "dataset": "t", "status": "ok", "payload": {"state": {}, "questions": Q}, "response": {"answers": ans},
             "raw_output": {"part_probabilities": pp, "weights_used": mix.renormalized_weights(w, set(pp)), "weights_config": w, "coverage": "all"}}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.jsonl")
            open(p, "w").write(json.dumps(r) + "\n")
            res = mix.replay(p, PROBE, None, progress=False)
        self.assertEqual(res["mismatch_rows"], 1)


if __name__ == "__main__":
    unittest.main()
