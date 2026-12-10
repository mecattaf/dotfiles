from array import array
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from vibevoice_teacher_compare import VOCABULARY, compare


class TeacherComparisonTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.reference, self.native = root / "reference", root / "native"
        self.reference.mkdir()
        self.native.mkdir()
        x = array("f", [0]) * (2 * VOCABULARY)
        x[2], x[VOCABULARY + 5], x[VOCABULARY + 8] = 4, 3, 2.75
        y = array("f", x)
        y[VOCABULARY + 8] = 3.125
        (self.reference / "teacher_logits.f32").write_bytes(x.tobytes())
        (self.native / "teacher_logits.f32").write_bytes(y.tobytes())
        ids = array("I", [2, 5]).tobytes()
        (self.reference / "teacher.u32").write_bytes(ids)
        (self.native / "teacher_input.u32").write_bytes(ids)
        (self.native / "teacher_greedy.u32").write_bytes(array("I", [2, 8]).tobytes())
        receipt = {
            "teacher_sha256": hashlib.sha256(ids).hexdigest(),
            "arrays": {"teacher_logits": {"shape": [2, VOCABULARY],
                "sha256": hashlib.sha256(x.tobytes()).hexdigest()}},
        }
        (self.reference / "receipt.json").write_text(json.dumps(receipt))

    def test_matched_prefix_reports_raw_margin_without_quality_claim(self):
        report = compare(self.reference, self.native)
        self.assertEqual(report["matching_argmax_steps"], 1)
        self.assertEqual(report["first_mismatch"], 1)
        self.assertEqual(report["steps"][1]["reference_top2_margin"], .25)
        self.assertEqual(report["steps"][1]["native_teacher_minus_native_choice"], -.125)

    def test_wrong_conditioning_prefix_rejected(self):
        (self.native / "teacher_input.u32").write_bytes(array("I", [9, 5]).tobytes())
        with self.assertRaisesRegex(ValueError, "forced prefix"):
            compare(self.reference, self.native)

    def test_changed_reference_logits_rejected(self):
        with (self.reference / "teacher_logits.f32").open("r+b") as output:
            output.write(array("f", [1]).tobytes())
        with self.assertRaisesRegex(ValueError, "capture receipt"):
            compare(self.reference, self.native)

    def test_exported_native_ids_must_match_raw_logits(self):
        (self.native / "teacher_greedy.u32").write_bytes(array("I", [2, 5]).tobytes())
        with self.assertRaisesRegex(ValueError, "greedy ID"):
            compare(self.reference, self.native)


if __name__ == "__main__":
    unittest.main()
