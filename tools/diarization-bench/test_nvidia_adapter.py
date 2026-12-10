"""Boundary tests for native NVIDIA evidence, independent of GPU inference."""
import unittest
from nvidia_adapter import normalize


def native_result():
    return {"text": "yes no", "speechlm": {
        "diarization": [{"start": 0.1, "end": 1.1, "speaker_slot": 0},
                        {"start": 0.5, "end": 1.5, "speaker_slot": 1}],
        "speaker_words": {
            "spk:1": [{"start": 0.2, "end": 0.8, "speaker_slot": 0, "text": "yes"}],
            "spk:0": [{"start": 0.6, "end": 1.2, "speaker_slot": 1, "text": "no"}]},
        "alignment_status": "aligned", "unaligned_words": 0}}


class NativeEvidenceTest(unittest.TestCase):
    def test_speaker_activity_keeps_overlap_and_uses_acoustic_slots(self):
        result = normalize(native_result(), "fixture", 2.0, {"audio_sha256": "sha"})
        self.assertEqual(result["status"], "complete")
        self.assertEqual([s["speaker"] for s in result["segments"]], ["slot:0", "slot:1"])
        self.assertLess(result["segments"][1]["start"], result["segments"][0]["end"])
        self.assertEqual([w["speaker"] for w in result["words"]], ["slot:0", "slot:1"])
        self.assertEqual(result["runtime"]["audio_sha256"], "sha")
        self.assertEqual(result["word_timing_kind"], "forced_alignment")

    def test_word_alignment_gaps_are_partial_evidence(self):
        raw = native_result()
        raw["speechlm"]["unaligned_words"] = 1
        result = normalize(raw, "fixture", 2.0, {})
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["produces_text"])
        self.assertEqual(result["runtime"]["native_text"], "yes no")

    def test_generic_word_spans_cannot_replace_missing_activity(self):
        with self.assertRaisesRegex(ValueError, "speaker activity"):
            normalize({"text": "yes", "words": []}, "fixture", 2.0, {})

    def test_native_boundaries_must_be_finite_and_inside_input(self):
        for invalid in (float("nan"), float("inf"), -1.0, 3.0):
            with self.subTest(invalid=invalid):
                raw = native_result()
                raw["speechlm"]["diarization"][0]["start"] = invalid
                with self.assertRaises(ValueError):
                    normalize(raw, "fixture", 2.0, {})


if __name__ == "__main__":
    unittest.main()
