import json
import math
import unittest
from prepare import clip_rows, json_bytes
from score import score, validate_rows


def row(start, end, speaker, text=None):
    value = {"start": start, "end": end, "speaker": speaker}
    if text is not None:
        value["text"] = text
    return value


def reference(rows, duration=8, words=None):
    return {"fixture_id": "test", "audio_duration": duration, "segments": rows,
            "words": words or [], "text_normalization": "test"}


def hypothesis(rows, duration=8, **extra):
    return {"fixture_id": "test", "audio_duration": duration, "covered_until": duration,
            "status": "complete", "timing_kind": "native", "segments": rows, **extra}


class ScoringTests(unittest.TestCase):
    def test_overlap_counts_both_speakers(self):
        result = score(reference([row(0, 2, "A"), row(1, 3, "B")]),
                       hypothesis([row(0, 2, "a")]))
        self.assertAlmostEqual(result["protocols"][0]["der"]["total"], 4)
        self.assertAlmostEqual(result["protocols"][0]["der"]["diarization error rate"], 0.5)

    def test_one_mapping_cannot_hide_mid_recording_id_swap(self):
        ref = [row(0, 2, "A"), row(2, 4, "B"), row(4, 6, "A"), row(6, 8, "B")]
        hyp = [row(0, 2, "a"), row(2, 4, "b"), row(4, 6, "b"), row(6, 8, "a")]
        result = score(reference(ref), hypothesis(hyp))
        self.assertAlmostEqual(result["protocols"][0]["der"]["diarization error rate"], 0.5)

    def test_secondary_is_plus_minus_250ms(self):
        result = score(reference([row(0, 2, "A")]), hypothesis([row(0.2, 1.8, "a")]))
        self.assertAlmostEqual(result["protocols"][0]["der"]["diarization error rate"], 0.2)
        self.assertAlmostEqual(result["protocols"][1]["der"]["diarization error rate"], 0)
        self.assertEqual(result["protocols"][1]["pyannote_collar_seconds"], 0.5)

    def test_partial_run_keeps_full_scoring_window(self):
        result = score(reference([row(0, 8, "A")]),
                       hypothesis([row(0, 4, "a")], covered_until=4, status="partial"))
        self.assertAlmostEqual(result["protocols"][0]["der"]["diarization error rate"], 0.5)
        self.assertEqual(result["input_coverage_fraction"], 0.5)
        self.assertFalse(result["complete"])

    def test_failed_run_is_not_dropped(self):
        result = score(reference([row(0, 8, "A")], words=[row(0, 1, "A", "hello")]),
                       hypothesis([], audio_duration=0, covered_until=0, status="failed", produces_text=True))
        self.assertEqual(result["protocols"][0]["der"]["diarization error rate"], 1)
        self.assertEqual(result["word_metrics"]["cpwer"]["error_rate"], 1)

    def test_cpwer_and_tcpwer_use_established_metrics(self):
        ref = reference([row(0, 1, "A")], 12, [row(0, 1, "A", "Hello!")])
        hyp = hypothesis([row(10, 11, "a", "hello")], 12, words=[row(10, 11, "a", "hello")])
        result = score(ref, hyp)
        self.assertEqual(result["word_metrics"]["cpwer"]["error_rate"], 0)
        self.assertGreater(result["word_metrics"]["tcpwer"]["error_rate"], 0)
        json.loads(json_bytes(result))  # Decimal timing components must serialize.
        hyp["timing_kind"] = "chunk_bounds"
        self.assertIsNone(score(ref, hyp)["word_metrics"]["tcpwer"])

    def test_reject_invalid_bounds_and_false_completion(self):
        for invalid in [row(-1, 1, "a"), row(0, math.nan, "a"), row(0, 9, "a")]:
            with self.assertRaises(ValueError):
                validate_rows([invalid], 8)
        with self.assertRaises(ValueError):
            score(reference([row(0, 8, "A")]), hypothesis([], covered_until=4))

    def test_crop_rebases_and_preserves_simultaneous_speakers(self):
        rows = [row(299, 302, "A"), row(301, 303, "B"), row(600, 601, "C")]
        self.assertEqual(clip_rows(rows, 300, 600), [row(0, 2, "A"), row(1, 3, "B")])

    def test_native_word_points_are_retained_without_empty_activity(self):
        ref = reference([row(0, 2, "A")], words=[row(0.5, 1, "A", "hello")])
        hyp = hypothesis([row(0, 2, "a")], words=[row(0.75, 0.75, "a", "hello")])
        result = score(ref, hyp)
        self.assertEqual(result["point_word_timestamps"], 1)
        self.assertEqual(result["word_metrics"]["cpwer"]["error_rate"], 0)
        self.assertEqual(result["word_metrics"]["tcpwer"]["error_rate"], 0)
        self.assertEqual(hyp["words"][0]["start"], hyp["words"][0]["end"])
        with self.assertRaises(ValueError):
            validate_rows([row(0.75, 0.75, "a")], 8)

    def test_literal_streaming_word_view_changes_cpwer_without_changing_der(self):
        ref = reference([row(0, 2, "A")], 2, [row(0, 2, "A", "hello")])
        hyp = hypothesis([row(0, 1, "a", "hel"), row(1, 2, "a", "lo")], 2,
                         timing_kind="chunk_bounds", produces_text=True)
        original = score(ref, hyp)
        hyp.update(transcription_segments=[row(0, 2, "a", "hello")],
                   transcription_timing_kind="chunk_bounds")
        joined = score(ref, hyp)
        self.assertGreater(original["word_metrics"]["cpwer"]["error_rate"], 0)
        self.assertEqual(joined["word_metrics"]["cpwer"]["error_rate"], 0)
        self.assertEqual(original["protocols"], joined["protocols"])
        self.assertIsNone(joined["word_metrics"]["tcpwer"])
        self.assertEqual(hyp["segments"][0]["text"], "hel")

    def test_reject_malformed_or_out_of_bounds_streaming_word_view(self):
        ref = reference([row(0, 2, "A")], 2)
        for rows, kind in [("hello", "chunk_bounds"),
                           ([None], "chunk_bounds"),
                           ([row(False, 2, "a", "hello")], "chunk_bounds"),
                           ([row(0, 3, "a", "hello")], "chunk_bounds"),
                           ([row(0, 2, "a", None)], "chunk_bounds"),
                           ([row(0, 2, "a", "hello")], "native")]:
            with self.subTest(rows=rows, kind=kind), self.assertRaises(ValueError):
                score(ref, hypothesis([], 2, transcription_segments=rows,
                                     transcription_timing_kind=kind))


if __name__ == "__main__":
    unittest.main()
