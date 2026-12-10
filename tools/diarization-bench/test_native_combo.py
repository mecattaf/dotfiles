import unittest
import copy
from combo_native import assign_word, compose
from diarizer_native import threshold_segments
from postprocess_salm import compose as compose_activity


class NativeCombo(unittest.TestCase):
    def test_native_160ms_anchor_is_not_whole_word_average(self):
        probabilities = [value for frame in range(40)
                         for value in ((0.8, 0.2) if frame < 16 else (0.1, 0.9))]
        speaker, means, _ = assign_word(0, 0.4, probabilities, 2, 0.01)
        self.assertEqual(speaker, 0)
        self.assertAlmostEqual(means[0], 0.8)

    def test_native_points_and_lowest_slot_ties_are_preserved(self):
        self.assertEqual(assign_word(0.01, 0.01, [0.2, 0.8, 0.5, 0.5], 2, 0.01)[0], 0)
        self.assertEqual(assign_word(0.02, 0.02, [0.2, 0.8, 0.1, 0.9], 2, 0.01)[0], 1)
        self.assertIsNone(assign_word(0, 0, [], 2, 0.01)[0])

    def test_activity_keeps_overlap_and_zero_padding(self):
        rows = threshold_segments([0.9, 0.9, 0.9, 0.1, 0.1, 0.8], 2, 0.01, 0.025)
        self.assertEqual(rows, [dict(start=0, end=0.01, speaker='nemo3:1'),
                                dict(start=0, end=0.02, speaker='nemo3:0'),
                                dict(start=0.02, end=0.025, speaker='nemo3:1')])

    def test_join_changes_attribution_without_dropping_words_or_points(self):
        asr = dict(fixture_id='fixture', status='complete', audio_duration=0.02,
                   runtime=dict(audio_sha256='same'), segments=[],
                   words=[dict(start=0, end=0.01, speaker='old:7', text='yes'),
                          dict(start=0.01, end=0.01, speaker='unknown', text='yes')])
        diar = dict(fixture_id='fixture', status='complete', audio_duration=0.02,
                    runtime=dict(audio_sha256='same'),
                    segments=[dict(start=0, end=0.02, speaker='nemo3:1')],
                    posterior=dict(frames=2, base_frame=0, speakers=2, frame_seconds=0.01))
        result = compose(asr, diar, [0.1, 0.9, 0.8, 0.9])
        self.assertEqual([word['speaker'] for word in result['words']], ['nemo3:1', 'nemo3:1'])
        self.assertEqual(result['source_asr_words'], asr['words'])
        self.assertEqual(result['words'][1]['start'], result['words'][1]['end'])
        self.assertEqual(result['words'][1]['assignment_active_slots_above05'], [0, 1])
        self.assertEqual(asr['words'][0]['speaker'], 'old:7')
        diar['runtime']['audio_sha256'] = 'different'
        with self.assertRaises(ValueError):
            compose(asr, diar, [0.1, 0.9, 0.8, 0.9])

    def test_global_mapping_keeps_overlapping_words_in_distinct_streams(self):
        asr = dict(fixture_id='fixture', status='complete', audio_duration=0.02,
                   runtime=dict(audio_sha256='same'),
                   segments=[dict(start=0, end=0.01, speaker='A'), dict(start=0.01, end=0.02, speaker='B')],
                   words=[dict(start=0, end=0.02, speaker='A', text='yes'),
                          dict(start=0.01, end=0.01, speaker='B', text='yes')])
        diar = dict(fixture_id='fixture', status='complete', audio_duration=0.02,
                    runtime=dict(audio_sha256='same'), segments=[],
                    posterior=dict(frames=2, base_frame=0, speakers=2, frame_seconds=0.01))
        result = compose(asr, diar, [0.1, 0.9, 0.8, 0.2], 'global-coactivity')
        self.assertEqual([word['speaker'] for word in result['words']], ['nemo3:1', 'nemo3:0'])
        self.assertEqual(result['runtime']['source_to_target_mapping'], {'A': 1, 'B': 0})
        self.assertEqual(result['source_asr_words'], asr['words'])
        self.assertFalse(result['runtime']['mapping_evidence']['reference_annotations_used'])
        ambiguous = compose(asr, diar, [0.5] * 4, 'global-coactivity')
        self.assertEqual(ambiguous['status'], 'partial')
        self.assertEqual([word['speaker'] for word in ambiguous['words']], ['unknown', 'unknown'])

    def test_activity_variant_requires_exact_source_slots_and_keeps_every_word(self):
        native = dict(fixture_id='same', status='complete', audio_duration=1,
                      runtime=dict(audio_sha256='same'), posterior=dict(sha256='probabilities'),
                      segments=[dict(start=0, end=0.5, speaker='slot:0')])
        asr = copy.deepcopy(native)
        asr['words'] = [dict(start=0.1, end=0.1, text='yes', speaker='slot:0'),
                        dict(start=0.1, end=0.4, text='yes', speaker='unknown')]
        post = copy.deepcopy(native)
        post['segments'] = [dict(start=0, end=0.8, speaker='slot:0'),
                            dict(start=0.2, end=0.9, speaker='slot:1')]
        result = compose_activity(asr, native, post)
        self.assertEqual(result['words'], asr['words'])
        self.assertEqual(result['segments'], post['segments'])
        self.assertEqual(result['source_asr_segments'], native['segments'])
        self.assertEqual(asr['segments'], native['segments'])
        native['segments'][0]['speaker'] = 'slot:1'
        with self.assertRaises(ValueError):
            compose_activity(asr, native, post)
        native['segments'][0]['speaker'] = 'slot:0'
        post['runtime']['audio_sha256'] = 'different'
        with self.assertRaises(ValueError):
            compose_activity(asr, native, post)


if __name__ == '__main__':
    unittest.main()
