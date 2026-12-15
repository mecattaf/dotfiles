# SPDX-License-Identifier: MIT
import json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare

def row(rid, p, part=None, tokens=None, group="G", qtype="choice"):
    ans = {"q": {"type": "choice", "choice": max(sorted(p), key=p.get), "probabilities": p}}
    raw = {"part_probabilities": {"utopia": {"q": part or p}}, "parts": {"utopia": {"tokens": tokens or 10}}}
    return {"run_id": rid, "dataset": group, "response": {"answers": ans}, "raw_output": raw}

def write(path, rows):
    with open(path, "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")

class Stats(unittest.TestCase):
    def test_wilson(self):
        lo, hi = compare.wilson(50, 100)
        self.assertAlmostEqual(lo, 0.4038, 3); self.assertAlmostEqual(hi, 0.5962, 3)
        self.assertEqual(compare.wilson(0, 0), [None, None])

    def test_buckets(self):
        self.assertEqual(compare.bucket_of(0.01), "<0.05"); self.assertEqual(compare.bucket_of(0.05), "<0.10")
        self.assertEqual(compare.bucket_of(0.19), "<0.20"); self.assertEqual(compare.bucket_of(0.2), ">=0.20")

    def test_tie_break_lexical(self):
        self.assertEqual(compare.argmax_lexical(["z", "a"], [.5, .5]), "a")

class Compare(unittest.TestCase):
    def test_identical(self):
        a = {"a": .7, "b": .3}
        r = compare.compare({"1": compare.normalize_row(row("1", a))}, {"1": compare.normalize_row(row("1", a))})
        m = r["scopes"]["mixed"]
        self.assertEqual(m["flips"], 0); self.assertEqual(m["abs_dp"]["max"], 0)
        self.assertEqual(r["token_counts"]["utopia"]["equal"], 1)

    def test_flip_and_bucket(self):
        ref = compare.normalize_row(row("1", {"a": .52, "b": .48}))
        nat = compare.normalize_row(row("1", {"a": .48, "b": .52}, tokens=11))
        r = compare.compare({"1": nat}, {"1": ref})
        m = r["scopes"]["mixed"]
        self.assertEqual(m["flips"], 1); self.assertEqual(m["flips_by_reference_margin"]["<0.05"], 1)
        self.assertAlmostEqual(m["abs_dp"]["max"], 0.04)
        self.assertEqual(r["token_counts"]["utopia"]["equal"], 0)
        self.assertGreater(m["mean_kl_ref_to_native"], 0)

    def test_noul_and_score(self):
        ref = {"id": "1", "response": {"answers": {"n": {"type": "noul", "noul": .3}, "s": {"type": "score", "score": 1, "probabilities": {"0": .5, "1": 0, "2": .5}}}}}
        nat = {"id": "1", "response": {"answers": {"n": {"type": "noul", "noul": .35}, "s": {"type": "score", "score": 1.2, "probabilities": {"0": .4, "1": 0, "2": .6}}}}}
        r = compare.compare({"1": compare.normalize_row(nat)}, {"1": compare.normalize_row(ref)})
        sd = r["scopes"]["mixed"]["score_expectation_delta"]
        self.assertEqual(sd["n"], 1); self.assertAlmostEqual(sd["max"], 0.2)

    def test_missing_rows_counted(self):
        a = compare.normalize_row(row("1", {"a": .7, "b": .3}))
        r = compare.compare({"2": a}, {"1": a})
        self.assertEqual(r["rows_compared"], 0); self.assertEqual(r["rows_native_only"], 1)

    def test_native_driver_row_shape(self):
        line = {"id": 3, "wall_s": 1, "response": {"answers": {"q": {"type": "choice", "choice": "a", "probabilities": {"a": 1, "b": 0}}},
                "provenance": {"part_probabilities": {"d3u": {"q": {"a": 1, "b": 0}}}, "parts": {"d3u": {"status": "used", "tokens": 7}}}}}
        n = compare.normalize_row(line)
        self.assertEqual(n["id"], "3"); self.assertEqual(n["tokens"], {"d3u": 7}); self.assertIn("d3u", n["parts"])

class Presets(unittest.TestCase):
    def _run(self, preset, nat_rows, ref_rows, **kw):
        res = compare.compare({r["run_id"]: compare.normalize_row(r) for r in nat_rows}, {r["run_id"]: compare.normalize_row(r) for r in ref_rows})
        return compare.evaluate_preset(preset, res, **kw)

    def test_t1_pass_and_fail(self):
        ref = [row("1", {"a": .6, "b": .4})]
        ok = self._run("T1", [row("1", {"a": .601, "b": .399})], ref)
        self.assertTrue(all(c["status"] != "fail" for c in ok))
        bad = self._run("T1", [row("1", {"a": .3, "b": .7})], ref)
        self.assertTrue(any(c["status"] == "fail" and "mean" in c["check"] for c in bad))
        self.assertTrue(any(c["status"] == "not_evaluated" for c in ok))  # D3 extra and absent parts

    def test_t1_flip_only_below_margin(self):
        ref = [row("1", {"a": .6, "b": .4})]  # margin 0.2 -> flip not permitted
        c = self._run("T1", [row("1", {"a": .39, "b": .61})], ref)
        self.assertTrue(any(x["status"] == "fail" and "margin" in x["check"] for x in c))

    def test_t2_karpo_looser(self):
        self.assertEqual(compare.PRESETS["T2"]["part"]["mean"]["karpo"], 0.010)
        self.assertEqual(compare.PRESETS["T2"]["part"]["mean"]["utopia"], 0.005)

    def test_t3_needs_published(self):
        ref = [row("1", {"a": .6, "b": .4})]
        c = self._run("T3", ref, ref)
        self.assertTrue(any(x["status"] == "not_evaluated" and "published" in x["check"] for x in c))
        c = self._run("T3", ref, ref, native_vs_published=.95, reference_vs_published=.99)
        self.assertTrue(any(x["status"] == "fail" and "published" in x["check"] for x in c))

class Cli(unittest.TestCase):
    def test_exit_codes(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with tempfile.TemporaryDirectory() as d:
            ref, nat, bad = (os.path.join(d, n) for n in ("ref.jsonl", "nat.jsonl", "bad.jsonl"))
            write(ref, [row("1", {"a": .6, "b": .4})]); write(nat, [row("1", {"a": .6, "b": .4})])
            write(bad, [row("1", {"a": .1, "b": .9})])
            js = os.path.join(d, "o.json"); md = os.path.join(d, "o.md")
            run = lambda n, *x: subprocess.run([sys.executable, os.path.join(here, "compare.py"), "--native", n, "--reference", ref, *x], capture_output=True, text=True)
            p = run(nat, "--preset", "T1", "--json-out", js, "--md-out", md)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("| scope |", open(md).read()); self.assertEqual(json.load(open(js))["rows_compared"], 1)
            self.assertEqual(run(bad, "--preset", "T1").returncode, 1)
            self.assertEqual(run(nat, "--preset", "T1", "--strict").returncode, 1)
            self.assertEqual(run(os.path.join(d, "missing")).returncode, 2)

if __name__ == "__main__":
    unittest.main()
