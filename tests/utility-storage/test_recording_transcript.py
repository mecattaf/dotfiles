"""Completion publication is local, immutable, explicit and retryable."""
import json
import hashlib
from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import recording_transcript_fixture as publisher


class TranscriptPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'call with spaces'
        self.source.mkdir()
        (self.source / 'asr-raw').mkdir()
        (self.source / 'transcript.md').write_text('# Finished call\n\nTom: hello.\n')
        (self.source / 'review-queue.md').write_text('# Review\n\nNone.\n')
        (self.source / 'asr-raw/manifest.json').write_text(json.dumps({
            'schema': 1, 'all_inference_gpu_backed': True,
            'asr_model': 'VibeVoice-ASR-Streaming-7B',
            'cleanup_models': ['qwen3.8-flash-next'],
        }))
        self.output = self.root / 'private output'

    def test_finished_snapshot_is_private_and_idempotent(self):
        with patch.dict(os.environ, {'RECORDINGS_ROOT': str(self.output)}):
            first = publisher.publish(self.source)
            receipt = (first / 'receipt.json').read_bytes()
            second = publisher.publish(self.source)
        self.assertEqual(first, second)
        self.assertEqual((second / 'receipt.json').read_bytes(), receipt)
        self.assertEqual(first.parent, self.output / 'transcripts')
        self.assertEqual(first.stat().st_mode & 0o777, 0o700)
        self.assertEqual((first / 'transcript.md').stat().st_mode & 0o777, 0o600)
        self.assertEqual((first / 'transcript.md').read_bytes(),
                         (self.source / 'transcript.md').read_bytes())
        self.assertTrue(json.loads(receipt)['review_required'])
        self.assertFalse(list(first.parent.glob('.pending-*')))

    def test_new_revision_preserves_previous_snapshot(self):
        first = publisher.publish(self.source, self.output)
        (self.source / 'transcript.md').write_text('# Revised completed transcript\n')
        second = publisher.publish(self.source, self.output)
        self.assertNotEqual(first, second)
        self.assertIn('Tom: hello.', (first / 'transcript.md').read_text())

    def test_raw_gufo_attempt_does_not_shadow_finished_legacy_completion(self):
        raw = self.source / 'asr-raw-gufo'
        raw.mkdir()
        (raw / 'run-config.json').write_text('{"backend":"gufo"}')
        (raw / 'attempt.body').write_text('{"error":"incomplete experiment"}')
        result = publisher.publish(self.source, self.output)
        self.assertEqual(json.loads((result / 'manifest.json').read_text())['asr_model'],
                         'VibeVoice-ASR-Streaming-7B')
        self.assertFalse((result / 'transcript.json').exists())
        self.assertEqual((raw / 'attempt.body').read_text(), '{"error":"incomplete experiment"}')

    def test_partial_or_bad_gufo_completion_markers_never_fall_back_to_legacy(self):
        for kind in ('typed-only', 'unqualified-manifest', 'bad-manifest',
                     'broken-manifest', 'broken-typed'):
            with self.subTest(kind=kind):
                source = self.root / kind
                shutil.copytree(self.source, source)
                raw = source / 'asr-raw-gufo'
                if kind != 'broken-typed':
                    raw.mkdir()
                if kind == 'typed-only':
                    (source / 'transcript.json').write_text('{}')
                elif kind == 'unqualified-manifest':
                    (raw / 'manifest.json').write_text(json.dumps({
                        'schema': 2, 'backend': 'gufo', 'qualified': False,
                        'all_inference_gpu_backed': True}))
                    (source / 'transcript.json').write_text('{}')
                elif kind == 'bad-manifest':
                    (raw / 'manifest.json').write_text('invalid completed Gufo JSON')
                    (source / 'transcript.json').write_text('{}')
                elif kind == 'broken-manifest':
                    (raw / 'manifest.json').symlink_to(source / 'missing-manifest')
                else:
                    (source / 'transcript.json').symlink_to(source / 'missing-transcript')
                with self.assertRaises((OSError, ValueError)):
                    publisher.publish(source, self.output)
                self.assertFalse(self.output.exists())

    def test_concurrent_duplicate_events_converge_without_partial_directories(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            targets = list(workers.map(lambda _: publisher.publish(self.source, self.output), range(2)))
        self.assertEqual(targets[0], targets[1])
        self.assertEqual(list((self.output / 'transcripts').iterdir()), [targets[0]])

    def test_missing_or_unfinished_outputs_never_publish(self):
        for name in publisher.FILES:
            with self.subTest(name=name):
                path = self.source / name
                original = path.read_bytes()
                path.unlink()
                with self.assertRaises(OSError):
                    publisher.publish(self.source, self.output)
                path.write_bytes(original)
        manifest = self.source / 'asr-raw/manifest.json'
        manifest.write_text('{"schema":1,"all_inference_gpu_backed":false}')
        with self.assertRaises(ValueError):
            publisher.publish(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_symlink_source_and_corrupted_existing_copy_are_refused(self):
        path = self.source / 'transcript.md'
        original = path.read_text()
        path.unlink()
        other = self.root / 'outside.md'
        other.write_text(original)
        path.symlink_to(other)
        with self.assertRaises(OSError):
            publisher.publish(self.source, self.output)
        path.unlink()
        path.write_text(original)
        target = publisher.publish(self.source, self.output)
        (target / 'transcript.md').write_text('corrupted')
        with self.assertRaises(ValueError):
            publisher.publish(self.source, self.output)
        self.assertEqual((target / 'transcript.md').read_text(), 'corrupted')

    def test_changing_source_during_staging_never_publishes(self):
        real = publisher.read_regular
        reads = 0
        def changing(path):
            nonlocal reads
            reads += 1
            if reads == 4:
                (self.source / 'transcript.md').write_text('changed after initial read')
            return real(path)
        with patch.object(publisher, 'read_regular', changing), self.assertRaises(ValueError):
            publisher.publish(self.source, self.output)
        self.assertFalse(list((self.output / 'transcripts').iterdir()))

    def gufo_fixture(self, source=None, canonical=True):
        source = self.source if source is None else source
        source.mkdir(parents=True, exist_ok=True)
        audio = b'unchanged private mixed capture'
        (source / 'mix.wav').write_bytes(audio)
        (source / 'transcript.md').write_text('# Gufo transcript\n\nAcoustic slot:0: hello.\n')
        (source / 'review-queue.md').write_text('# Review\n\nNone.\n')
        manifest = {
            'schema': 2, 'backend': 'gufo', 'qualified': True,
            'all_inference_gpu_backed': True, 'asr_model': 'nemotron-3.5-transcribe',
            'raw_decoder_text_available': True, 'lexical_output_empty': False,
            'source': {'path': 'mix.wav', 'size': len(audio), 'sha256': hashlib.sha256(audio).hexdigest()},
            'artifacts': {name: hashlib.sha256((source / name).read_bytes()).hexdigest()
                          for name in ('transcript.md', 'review-queue.md')},
        }
        raw = source / ('asr-raw-gufo' if canonical else 'asr-raw')
        raw.mkdir(exist_ok=True)
        payload = {
            'text': 'hello.', 'words': [{'word': 'hello.', 'start': 0, 'end': 1, 'speaker': 'slot:0'}],
            'segments': [{'text': '', 'start': 0, 'end': 1, 'speaker': 'slot:0'}],
            'raw_model_text': '<spk:0> hello.',
        }
        manifest['structured_payload_sha256'] = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False
        ).encode('utf-8')).hexdigest()
        (raw / 'manifest.json').write_text(json.dumps(manifest))
        (source / 'transcript.json').write_text(json.dumps({**payload, 'manifest': manifest}))
        return manifest

    def test_qualified_gufo_snapshot_selects_native_manifest_and_preserves_structured_words(self):
        self.gufo_fixture()
        first = publisher.publish(self.source, self.output)
        second = publisher.publish(self.source, self.output)
        self.assertEqual(first, second)
        manifest = json.loads((first / 'manifest.json').read_text())
        self.assertEqual(manifest['backend'], 'gufo')
        self.assertEqual((first / 'transcript.json').read_bytes(), (self.source / 'transcript.json').read_bytes())
        self.assertEqual((first / 'transcript.json').stat().st_mode & 0o777, 0o600)

    def test_gufo_requires_qualified_gpu_matching_source_and_lexical_outputs(self):
        for field in ('qualified', 'all_inference_gpu_backed', 'backend', 'source', 'artifacts'):
            with self.subTest(field=field):
                manifest = self.gufo_fixture()
                if field in ('qualified', 'all_inference_gpu_backed'):
                    manifest[field] = False
                elif field == 'backend':
                    manifest[field] = 'vibevoice'
                elif field == 'source':
                    manifest['source']['sha256'] = '0' * 64
                else:
                    manifest['artifacts']['transcript.md'] = '0' * 64
                (self.source / 'asr-raw-gufo/manifest.json').write_text(json.dumps(manifest))
                with self.assertRaises(ValueError):
                    publisher.publish(self.source, self.output)
                self.assertFalse(self.output.exists())

    def test_gufo_current_capture_and_structured_manifest_must_match(self):
        self.gufo_fixture()
        (self.source / 'mix.wav').write_bytes(b'changed after transcription')
        with self.assertRaisesRegex(ValueError, 'source hash'):
            publisher.publish(self.source, self.output)
        self.gufo_fixture()
        structured = json.loads((self.source / 'transcript.json').read_text())
        structured['manifest']['asr_model'] = 'different backend'
        (self.source / 'transcript.json').write_text(json.dumps(structured))
        with self.assertRaisesRegex(ValueError, 'manifest disagree'):
            publisher.publish(self.source, self.output)

    def test_gufo_candidate_subdirectory_is_never_selected_or_staged_as_completion(self):
        for name in publisher.FILES:
            (self.source / name).unlink()
        candidate = self.source / 'gufo-candidate'
        self.gufo_fixture(candidate, canonical=False)
        with self.assertRaises(OSError):
            publisher.publish(self.source, self.output)
        with self.assertRaisesRegex(ValueError, 'candidate artifacts'):
            publisher.publish(candidate, self.output)
        self.assertFalse(self.output.exists())

    def test_gufo_payload_tampering_is_rejected_even_with_unchanged_embedded_manifest(self):
        for field in ('text', 'words', 'segments', 'raw_model_text'):
            with self.subTest(field=field):
                self.gufo_fixture()
                path = self.source / 'transcript.json'
                structured = json.loads(path.read_text())
                if field in ('text', 'raw_model_text'):
                    structured[field] = 'different lexical output'
                else:
                    structured[field][0]['speaker'] = 'different speaker'
                    structured[field][0]['end'] = 999
                path.write_text(json.dumps(structured))
                with self.assertRaisesRegex(ValueError, 'completion digest'):
                    publisher.publish(self.source, self.output)
                self.assertFalse(self.output.exists())

    def test_gufo_requires_schema_two_and_genuine_raw_output_for_nonempty_transcript(self):
        for invalid in ('old-schema', 'missing-raw', 'empty-raw', 'raw-metadata'):
            with self.subTest(invalid=invalid):
                self.gufo_fixture()
                manifest_path = self.source / 'asr-raw-gufo/manifest.json'
                path = self.source / 'transcript.json'
                structured = json.loads(path.read_text())
                manifest = structured['manifest']
                if invalid == 'old-schema':
                    manifest['schema'] = 1
                elif invalid == 'missing-raw':
                    del structured['raw_model_text']
                elif invalid == 'empty-raw':
                    structured['raw_model_text'] = ''
                else:
                    manifest['raw_decoder_text_available'] = False
                manifest_path.write_text(json.dumps(manifest))
                path.write_text(json.dumps(structured))
                with self.assertRaises(ValueError):
                    publisher.publish(self.source, self.output)
                self.assertFalse(self.output.exists())

    def test_gufo_silent_complete_payload_can_publish_with_explicit_unavailable_raw_text(self):
        self.gufo_fixture()
        path = self.source / 'transcript.json'
        structured = json.loads(path.read_text())
        manifest = structured['manifest']
        structured.update(text='', words=[], segments=[], raw_model_text=None)
        manifest.update(raw_decoder_text_available=False, lexical_output_empty=True)
        (self.source / 'transcript.md').write_text('# Call transcript\n\nThe model returned no lexical text.\n')
        (self.source / 'review-queue.md').write_text('# Review\n\nNo model-reported failures.\n')
        manifest['artifacts'] = {name: hashlib.sha256((self.source / name).read_bytes()).hexdigest()
                                 for name in ('transcript.md', 'review-queue.md')}
        payload = {key: structured[key] for key in ('text', 'words', 'segments', 'raw_model_text')}
        manifest['structured_payload_sha256'] = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False
        ).encode('utf-8')).hexdigest()
        (self.source / 'asr-raw-gufo/manifest.json').write_text(json.dumps(manifest))
        path.write_text(json.dumps(structured))
        result = publisher.publish(self.source, self.output)
        self.assertIsNone(json.loads((result / 'transcript.json').read_text())['raw_model_text'])

    @unittest.skipUnless(os.environ.get('RECORDING_STAGE_BIN'), 'built package CLI not supplied')
    def test_packaged_cli_resolves_local_storage_and_reuses_exact_receipt(self):
        command = [os.environ['RECORDING_STAGE_BIN'], str(self.source)]
        env = {**os.environ, 'RECORDINGS_ROOT': str(self.output)}
        first = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
        target = Path(first.stdout.strip())
        self.assertEqual(target.parent, self.output / 'transcripts')
        before = (target / 'receipt.json').read_bytes()
        second = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
        self.assertEqual(second.stdout, first.stdout)
        self.assertEqual((target / 'receipt.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
