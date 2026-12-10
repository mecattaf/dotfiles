import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from diarizer_common import capture
from vibevoice_streaming_bench import (MODEL, REVISION, chunk_rows, normalize_native,
    run, scoring_views, sha, strict_json)


def native(duration=2):
    proof = dict(backend='hip', device_type='gpu', device_name='test GPU', execution_verified=True, cpu_fallback=False)
    return dict(backend='vibevoice-streaming-native-hip', audio_samples=int(duration*24000), sample_rate=24000,
        text='Speaker 0: hello', raw_model_text='Speaker 0: hello<|text_chunk_end|>',
        segments=[dict(start=0, end=duration, text='hello', speaker='speaker:0')],
        segment_timestamp_source='chunk_bounds', chunks=1, incomplete=False,
        inference_provenance=dict(source='call-diarization:vibevoice-streaming-native-hip:60d858:chunk26-v1',
                                  audio_encoder=copy.deepcopy(proof), text_decoder=copy.deepcopy(proof)))


class StreamingViewTests(unittest.TestCase):
    def test_split_speaker_tag_and_word_use_literal_characters(self):
        text, rows = chunk_rows([dict(start=0, end=1, text='Spea'),
                                 dict(start=1, end=2, text='ker 3: hel'),
                                 dict(start=2, end=3, text='lo [Unknown]')])
        original = copy.deepcopy(rows)
        views = scoring_views(text, rows, 3)
        self.assertEqual(views['transcription_segments'],
                         [dict(start=1, end=3, speaker='speaker:3', text=' hello [Unknown]')])
        self.assertEqual([r['text'] for r in views['segments']], ['hel', 'lo [Unknown]'])
        self.assertEqual(rows, original)
        self.assertEqual(views['native_typed_segments'], original)

    def test_exact_events_separated_without_filling_gaps(self):
        text, rows = chunk_rows([dict(start=0, end=1, text='Speaker 0: hello'),
                                 dict(start=1, end=2, text='[Silence]'),
                                 dict(start=2, end=3, text=' world')])
        views = scoring_views(text, rows, 3)
        self.assertEqual([(r['start'], r['end']) for r in views['segments']], [(0,1),(2,3)])
        self.assertEqual(len(views['non_speech_events']), 1)
        self.assertEqual([r['text'] for r in views['transcription_segments']], [' hello', ' world'])
        self.assertEqual(len(views['native_typed_segments']), 3)

    def test_unknown_text_and_overlapping_speakers_are_retained(self):
        text, rows = chunk_rows([dict(start=0, end=2, text='unattributed [Mystery] Speaker 2: yes Speaker 5: no'),
                                 dict(start=2, end=3, text=' Speaker 2: again')])
        views = scoring_views(text, rows, 3)
        self.assertEqual([r['speaker'] for r in views['segments']],
                         ['unattributed','speaker:2','speaker:5','speaker:2'])
        self.assertEqual([r['end'] for r in views['segments'][:3]], [2,2,2])
        self.assertFalse(views['non_speech_events'])
        self.assertIn('[Mystery]', views['transcription_segments'][0]['text'])

    def test_reject_dropped_text_and_bad_bounds(self):
        for rows in [[dict(start=0,end=1,text='hel',speaker=None)],
                     [dict(start=0,end=4,text='hello',speaker=None)],
                     [dict(start=True,end=1,text='hello',speaker=None)], [None]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                scoring_views('hello', rows, 3)

    def test_gpu_unknown_or_cpu_fallback_cannot_qualify(self):
        for name, value in [('execution_verified',False), ('cpu_fallback',True), ('device_name','')]:
            raw = native();raw['inference_provenance']['text_decoder'][name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                normalize_native(raw, 2)

    def test_complete_chunk_count_and_provenance_are_required(self):
        raw = native(3);raw['chunks'] = 1
        with self.assertRaisesRegex(ValueError, 'every input chunk'):
            normalize_native(raw, 3)
        raw['incomplete'] = True
        raw['segments'][0]['end'] = 22*3200/24000
        normalized = normalize_native(raw, 3)
        self.assertEqual(normalized['status'], 'partial')
        self.assertAlmostEqual(normalized['covered_until'], 22*3200/24000)
        raw = native();raw['segment_timestamp_source']='native'
        with self.assertRaises(ValueError):normalize_native(raw, 2)

    def test_no_invented_word_times_or_silent_duplicate_keys(self):
        self.assertEqual(normalize_native(native(),2)['words'], [])
        raw=native();raw['words']=[dict(start=0,end=1,word='hello')]
        with self.assertRaises(ValueError):normalize_native(raw,2)
        with self.assertRaises(ValueError):strict_json('{"chunks":1,"chunks":2}')


class CaptureTests(unittest.TestCase):
    def test_native_stdout_failure_and_source_are_immutable(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); model=root/'model';model.mkdir()
            for name in ['config.json','tokenizer.json']:(model/name).write_text('{}')
            (model/'preprocessor_config.json').write_text(json.dumps(dict(target_sample_rate=24000,
                speech_tok_compress_ratio=3200,chunk_frames=22,lookahead_frames=4,normalize_audio=False)))
            audio=root/'audio.wav'
            with wave.open(str(audio),'wb') as wav:
                wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(24000);wav.writeframes(b'\0\0'*48000)
            binary=root/'gufo';binary.write_bytes(b'fake native executable')
            args=SimpleNamespace(audio=audio,fixture_id='test',model_dir=model,model_revision=REVISION,
                output=root/'result.json',mode='recording',paced=False,gufo=binary,context='',language='en',
                context_capacity=65536,max_total_tokens=65536,noise_seed=42)
            original=sha(audio)
            def invoke(argv,stdout,stderr,check):
                self.assertIn('--vibevoice-noise-seed',argv)
                self.assertNotIn('--live',argv)
                stdout.write(json.dumps(native()).encode());return SimpleNamespace(returncode=0)
            with patch('vibevoice_streaming_bench.subprocess.run',side_effect=invoke), patch('sys.argv',[__file__]):
                self.assertEqual(capture(args,MODEL,'chunk_bounds',run),0)
            result=json.loads(args.output.read_text())
            self.assertEqual(result['raw_text'],native()['raw_model_text'])
            self.assertEqual(sha(audio),original)
            self.assertTrue(result['runtime']['source_audio_unchanged'])
            with self.assertRaises(FileExistsError):capture(args,MODEL,'chunk_bounds',run)
            args.output=root/'failed.json'
            def failure(argv,stdout,stderr,check):
                stderr.write(b'original native failure');return SimpleNamespace(returncode=1)
            with patch('vibevoice_streaming_bench.subprocess.run',side_effect=failure), patch('sys.argv',[__file__]):
                self.assertEqual(capture(args,MODEL,'chunk_bounds',run),1)
            failed=json.loads(args.output.read_text())
            self.assertEqual(failed['status'],'failed')
            self.assertTrue(failed['produces_text'])
            self.assertEqual(failed['covered_until'],0)
            self.assertEqual(failed['segments'],[])
            self.assertEqual(args.output.with_suffix('.stderr.log').read_bytes(),b'original native failure')


if __name__ == '__main__':
    unittest.main()
