"""Validate rich-event handling without loading a model or inventing identity."""
import unittest
from vibevoice_offline import NON_SPEECH_EVENTS, native_segments


class RichEventsTest(unittest.TestCase):
    def test_explicit_nonlexical_events_stay_verbatim_outside_speech(self):
        rows = [{"Start": index, "End": index + 0.5, "Content": marker}
                for index, marker in enumerate(sorted(NON_SPEECH_EVENTS))]
        segments, events, invalid = native_segments(rows, 8)
        self.assertEqual(segments, [])
        self.assertEqual(events, rows)
        self.assertEqual(invalid, [])
        self.assertTrue(native_segments([{"Start": 0, "End": 1, "Content": "[Unrecognized]"}], 8)[2])
    def test_explicit_silence_needs_no_speaker_and_is_not_speech(self):
        parsed = [{"Start": 0, "End": 1, "Content": "[Silence]"},
                  {"Start": 1, "End": 2, "Speaker": 3, "Content": "silence"}]
        segments, events, errors = native_segments(parsed, 2)
        self.assertEqual(errors, [])
        self.assertEqual(events, [parsed[0]])
        self.assertEqual(segments, [{"start": 1, "end": 2, "speaker": "3", "text": "silence"}])

    def test_spoken_words_without_speaker_remain_invalid(self):
        segments, events, errors = native_segments(
            [{"Start": 0, "End": 1, "Content": "spoken words"}], 2)
        self.assertEqual(segments, [])
        self.assertEqual(events, [])
        self.assertEqual(len(errors), 1)

    def test_silence_is_still_required_to_have_valid_times(self):
        _, events, errors = native_segments(
            [{"Start": 2, "End": 3, "Content": "[Silence]"}], 2)
        self.assertEqual(events, [])
        self.assertEqual(len(errors), 1)


if __name__ == "__main__":
    unittest.main()
