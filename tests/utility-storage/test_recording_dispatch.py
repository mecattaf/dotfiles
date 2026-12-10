"""Storage-owner dispatch keeps source audio and retains failed compute work."""
import contextlib
import importlib.machinery
import io
import os
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch

import json
import recording_transcript_fixture as recording_transcript


source = os.environ.get('CALL_DIARIZE_REMOTE_SCRIPT',
                        str(Path(__file__).parents[2] / 'home/dot_local/bin/call-diarize-remote'))
module = types.ModuleType('call_diarize_remote')
module.__file__ = source
importlib.machinery.SourceFileLoader(module.__name__, source).exec_module(module)


class RecordingDispatchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / 'recording with spaces'
        self.source.mkdir()
        (self.source / 'mix.wav').write_bytes(b'original recording')
        self.commands = []

    def fake_run(self, command, *, check):
        self.assertTrue(check)
        self.commands.append(command)

    def test_results_return_before_scratch_removal_and_source_audio_is_excluded(self):
        module.dispatch(self.source, ['--hotwords', 'two words'], self.fake_run)
        create, upload, worker, download, publish, cleanup = self.commands
        remote = create[-1]
        self.assertEqual(create[-4:-1], ['mkdir', '-m', '700'])
        self.assertEqual(worker, ['fleet-exec', 'strix-coordinator', '--cwd', remote,
                                  '--', 'call-diarize', remote, '--hotwords', 'two words'])
        self.assertEqual(upload[-2:], [str(self.source) + '/', 'strix-coordinator:' + remote + '/'])
        self.assertEqual(download[-1], str(self.source) + '/')
        for audio in ('mix.wav', 'far.wav', 'near.wav'):
            self.assertIn(audio, download)
        self.assertIn('--checksum', upload)
        self.assertIn('--checksum', download)
        self.assertEqual(publish, [module.sys.executable,
                                  str(Path(source).with_name('recording-transcript-stage')),
                                  str(self.source)])
        self.assertEqual(cleanup[-4:], ['rm', '-rf', '--', remote])
        self.assertEqual((self.source / 'mix.wav').read_bytes(), b'original recording')

    def test_failed_processing_or_return_keeps_compute_scratch_and_source(self):
        for failed_step in (2, 3, 4, 5):
            with self.subTest(step=failed_step):
                self.commands.clear()

                def failure(command, *, check):
                    self.fake_run(command, check=check)
                    if len(self.commands) == failed_step:
                        raise subprocess.CalledProcessError(23, command)

                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr), self.assertRaises(subprocess.CalledProcessError):
                    module.dispatch(self.source, [], failure)
                self.assertIn('Compute scratch retained at strix-coordinator:/tmp/', stderr.getvalue())
                self.assertFalse(any('rm' in command for command in self.commands))
                if failed_step < 5:
                    self.assertFalse(any(command[-2].endswith('/recording-transcript-stage')
                                         for command in self.commands))
                self.assertEqual((self.source / 'mix.wav').read_bytes(), b'original recording')

    def test_candidate_status_returns_evidence_without_publication_and_preserves_nonzero(self):
        def candidate(command, *, check):
            self.fake_run(command, check=check)
            if command[0] == 'fleet-exec':
                raise subprocess.CalledProcessError(2, command)
            if command[0] == 'rsync' and command[-1] == str(self.source) + '/':
                (self.source / 'gufo-candidate').mkdir()
                (self.source / 'gufo-candidate/review-queue.md').write_text('Incomplete alignment')

        with self.assertRaises(subprocess.CalledProcessError) as raised:
            module.dispatch(self.source, ['--asr-backend', 'gufo'], candidate)
        self.assertEqual(raised.exception.returncode, 2)
        self.assertTrue((self.source / 'gufo-candidate/review-queue.md').exists())
        self.assertEqual([item[0] for item in self.commands], ['ssh', 'rsync', 'fleet-exec', 'rsync', 'ssh'])
        self.assertEqual(self.commands[-1][-4:], ['rm', '-rf', '--', self.commands[0][-1]])

    def test_candidate_copyback_failure_retains_compute_evidence(self):
        def candidate_failed_return(command, *, check):
            self.fake_run(command, check=check)
            if command[0] == 'fleet-exec':
                raise subprocess.CalledProcessError(2, command)
            if command[0] == 'rsync' and command[-1] == str(self.source) + '/':
                raise subprocess.CalledProcessError(23, command)

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(subprocess.CalledProcessError) as raised:
            module.dispatch(self.source, [], candidate_failed_return)
        self.assertEqual(raised.exception.returncode, 23)
        self.assertIn('Compute scratch retained', stderr.getvalue())
        self.assertFalse(any('rm' in command for command in self.commands))

    def test_qualified_explicit_candidate_returns_without_publishing_stale_legacy_completion(self):
        (self.source / 'asr-raw').mkdir()
        (self.source / 'transcript.md').write_text('# Existing legacy transcript\n')
        (self.source / 'review-queue.md').write_text('# Existing review\n')
        (self.source / 'asr-raw/manifest.json').write_text(json.dumps({
            'schema': 1, 'all_inference_gpu_backed': True,
        }))

        def qualified_candidate(command, *, check):
            self.fake_run(command, check=check)
            if command[0] == 'rsync' and command[-1] == str(self.source) + '/':
                (self.source / 'experiment').mkdir()
                (self.source / 'experiment/transcript.md').write_text('# Qualified candidate\n')
            if command[-2].endswith('/recording-transcript-stage'):
                self.fail('explicit candidate must not publish the stale canonical transcript')

        module.dispatch(self.source, ['--gufo-output-dir', 'experiment'], qualified_candidate)
        self.assertEqual((self.source / 'experiment/transcript.md').read_text(), '# Qualified candidate\n')
        self.assertEqual((self.source / 'transcript.md').read_text(), '# Existing legacy transcript\n')
        self.assertEqual([item[0] for item in self.commands], ['ssh', 'rsync', 'fleet-exec', 'rsync', 'ssh'])
        self.assertEqual((self.source / 'mix.wav').read_bytes(), b'original recording')

    def test_explicit_canonical_directory_and_last_output_option_control_publication(self):
        cases = (
            (['--gufo-output-dir', '.'], True),
            (['--gufo-output-dir=nested/..'], True),
            (['--gufo-output-dir', 'experiment', '--gufo-output-dir=.'], True),
            (['--gufo-output-dir=.', '--gufo-output-dir', 'experiment'], False),
        )
        for arguments, publishes in cases:
            with self.subTest(arguments=arguments):
                self.commands.clear()
                module.dispatch(self.source, arguments, self.fake_run)
                self.assertEqual(any(command[-2].endswith('/recording-transcript-stage')
                                     for command in self.commands), publishes)
                self.assertEqual(self.commands[-1][-4:], ['rm', '-rf', '--', self.commands[0][-1]])

    def test_qualified_candidate_copyback_failure_retains_compute_evidence(self):
        def failed_return(command, *, check):
            self.fake_run(command, check=check)
            if command[0] == 'rsync' and command[-1] == str(self.source) + '/':
                raise subprocess.CalledProcessError(23, command)

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(subprocess.CalledProcessError) as raised:
            module.dispatch(self.source, ['--gufo-output-dir=experiment'], failed_return)
        self.assertEqual(raised.exception.returncode, 23)
        self.assertIn('Compute scratch retained', stderr.getvalue())
        self.assertFalse(any('rm' in command for command in self.commands))

    def test_remote_output_directory_must_be_call_relative_including_argparse_abbreviations(self):
        for option in ('--gufo-output-dir', '--gufo-out', '--g'):
            for path in ('/tmp/unreturned', '../outside', 'nested/../../outside', '~/outside', ''):
                with self.subTest(option=option, path=path), self.assertRaisesRegex(ValueError, 'recording'):
                    module.dispatch(self.source, [option + '=' + path], self.fake_run)
        with self.assertRaisesRegex(ValueError, 'requires'):
            module.dispatch(self.source, ['--gufo-output-dir'], self.fake_run)
        self.assertFalse(self.commands)
        module.dispatch(self.source, ['--gufo-output-dir', 'gufo-candidate'], self.fake_run)
        self.assertIn('gufo-candidate', self.commands[2])

    def test_returned_completion_reaches_real_local_publisher_before_scratch_cleanup(self):
        output = self.source.parent / 'private transcripts'

        def dispatch_fixture(command, *, check):
            self.fake_run(command, check=check)
            if command[0] == 'rsync' and command[-1] == str(self.source) + '/':
                (self.source / 'asr-raw').mkdir()
                (self.source / 'transcript.md').write_text('# Finished fixture\n')
                (self.source / 'review-queue.md').write_text('# Review fixture\n')
                (self.source / 'asr-raw/manifest.json').write_text(json.dumps({
                    'schema': 1, 'all_inference_gpu_backed': True,
                    'asr_model': 'fixture ASR',
                }))
            if command[-2].endswith('/recording-transcript-stage'):
                recording_transcript.publish(Path(command[-1]))
                self.assertFalse(any('rm' in item for item in self.commands))

        with patch.dict(os.environ, {'RECORDINGS_ROOT': str(output)}):
            module.dispatch(self.source, [], dispatch_fixture)
        snapshots = list((output / 'transcripts').iterdir())
        self.assertEqual(len(snapshots), 1)
        self.assertEqual((snapshots[0] / 'transcript.md').read_text(), '# Finished fixture\n')
        self.assertTrue(json.loads((snapshots[0] / 'receipt.json').read_text())['review_required'])
        self.assertEqual(self.commands[-1][-4:], ['rm', '-rf', '--', self.commands[0][-1]])

    def test_successful_worker_exit_without_finished_artifacts_does_not_publish(self):
        output = self.source.parent / 'private transcripts'

        def missing_outputs(command, *, check):
            self.fake_run(command, check=check)
            if command[-2].endswith('/recording-transcript-stage'):
                recording_transcript.publish(Path(command[-1]))

        stderr = io.StringIO()
        with patch.dict(os.environ, {'RECORDINGS_ROOT': str(output)}):
            with contextlib.redirect_stderr(stderr), self.assertRaises(OSError):
                module.dispatch(self.source, [], missing_outputs)
        self.assertIn('Compute scratch retained', stderr.getvalue())
        self.assertFalse(output.exists())
        self.assertFalse(any('rm' in item for item in self.commands))
