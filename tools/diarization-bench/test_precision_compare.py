"""CPU checks for the exact-payload audit (requires pinned gguf-py)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(os.environ["PRECISION_LLAMA_SOURCE"]) / "gguf-py"))
import gguf
import numpy as np


class PrecisionComparisonTest(unittest.TestCase):
    def run_comparison(self, *, changed=False, extra=False, selected=None):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("original", "candidate"):
                writer = gguf.GGUFWriter(root / f"{name}.gguf", arch="llama")
                writer.add_name("CPU payload fixture")
                writer.add_tensor("one.weight", np.array(
                    [1.0, np.nextafter(np.float32(-2.0), np.float32(-3.0))
                     if changed and name == "candidate" else -2.0], dtype=np.float32))
                if extra and name == "candidate":
                    writer.add_tensor("extra.weight", np.array([4.0], dtype=np.float32))
                writer.write_header_to_file()
                writer.write_kv_data_to_file()
                writer.write_tensors_to_file()
                writer.close()
            command = [sys.executable, str(Path(__file__).with_name("precision_compare.py")),
                       "--llama-source", os.environ["PRECISION_LLAMA_SOURCE"],
                       "--original", str(root / "original.gguf"),
                       "--candidate", str(root / "candidate.gguf"),
                       "--output", str(root / "comparison.json")]
            if selected:
                command += ["--types", selected]
            result = subprocess.run(command, capture_output=True, text=True)
            return result.returncode, json.loads((root / "comparison.json").read_text())

    def test_identical_payloads(self):
        code, result = self.run_comparison()
        self.assertEqual(code, 0)
        self.assertTrue(result["all_selected_tensors_identical"])
        self.assertEqual(result["compared_tensor_count"], 1)

    def test_changed_payload_is_detected(self):
        code, result = self.run_comparison(changed=True)
        self.assertEqual(code, 2)
        self.assertFalse(result["tensors"][0]["match"])
        self.assertEqual(result["tensors"][0]["float32_delta"]["max_ulp"], 1)
        self.assertEqual(result["tensors"][0]["float32_delta"]["different_values"], 1)

    def test_extra_tensor_is_not_equal(self):
        code, result = self.run_comparison(extra=True)
        self.assertEqual(code, 2)
        self.assertEqual(result["candidate_only_tensors"], ["extra.weight"])

    def test_empty_type_selection_is_not_proof(self):
        code, result = self.run_comparison(selected="BF16")
        self.assertEqual(code, 2)
        self.assertFalse(result["all_selected_tensors_identical"])


if __name__ == "__main__":
    unittest.main()
