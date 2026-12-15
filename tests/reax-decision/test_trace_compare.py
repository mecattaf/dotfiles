# SPDX-License-Identifier: MIT
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import numpy as np
    import trace_compare as tc
except ImportError:
    np = None

@unittest.skipIf(np is None, "numpy not available (use the compute Python closure)")
class T(unittest.TestCase):
    def mk(self, rng, noise):
        t = [rng.normal(size=64) for _ in range(10)]
        n = [x + rng.normal(size=64) * s for x, s in zip(t, noise)]
        return {"layers": n, "final_hidden": n[-1], "logits": None}, {"layers": t, "final_hidden": t[-1], "logits": None}

    def test_identical(self):
        n, t = self.mk(np.random.default_rng(0), [0] * 10)
        r = tc.compare_traces(n, t)
        self.assertIsNone(r["first_jump_layer"]); self.assertEqual(r["max_rel_l2"], 0); self.assertAlmostEqual(r["final_hidden"]["cosine"], 1.0)

    def test_jump_found(self):
        n, t = self.mk(np.random.default_rng(1), [0.01 * (i + 1) for i in range(5)] + [0.9] * 5)
        r = tc.compare_traces(n, t)
        self.assertEqual(r["first_jump_layer"], 5)

    def test_smooth_growth_has_no_jump(self):
        n, t = self.mk(np.random.default_rng(2), [0.01 * (i + 1) for i in range(10)])
        self.assertIsNone(tc.compare_traces(n, t)["first_jump_layer"])

    def test_size_mismatch(self):
        n, t = self.mk(np.random.default_rng(3), [0] * 10)
        n["layers"][3] = n["layers"][3][:10]
        with self.assertRaises(ValueError): tc.compare_traces(n, t)

    def test_json_and_npz_roundtrip(self):
        rng = np.random.default_rng(4)
        with tempfile.TemporaryDirectory() as d:
            layers = [rng.normal(size=8) for _ in range(3)]
            j = os.path.join(d, "n.json")
            json.dump({"schema": "reax-d3-layer-trace-v1", "layers": [{"layer": i, "question_residuals": x.tolist()} for i, x in enumerate(layers)],
                       "logits": [[1.0, 2.0]]}, open(j, "w"))
            z = os.path.join(d, "t.npz"); np.savez(z, layers=np.stack(layers), logits=np.array([[1.0, 2.0]]))
            r = tc.compare_traces(tc.load_trace(j), tc.load_trace(z))
            self.assertEqual(r["max_rel_l2"], 0); self.assertEqual(r["logits"]["max_abs_delta"], 0)

if __name__ == "__main__":
    unittest.main()
