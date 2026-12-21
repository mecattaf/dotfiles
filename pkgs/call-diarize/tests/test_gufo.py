from __future__ import annotations

import io
import importlib.machinery
import json
import os
import shutil
import subprocess
import tempfile
import threading
import types
import unittest
import wave
from contextlib import contextmanager, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from call_diarize.cli import execute, parser
from call_diarize.gufo import configured_revision, output_token_budget, structured_payload_sha256, transcriptions_url, validate_response
from call_diarize.pipeline import load_json


def response():
    component = {"device_type": "gpu", "device_name": "test GPU", "backend": "vulkan",
                 "execution_verified": True, "cpu_fallback": False}
    return {"text": "Yes. Yes. Preserve the final word.",
            "raw_model_text": "<spk:0> Yes. <spk:1> Yes. Preserve the final word.", "duration": 2.0,
            "segments": [{"start": 0.1, "end": 1.0, "speaker": "0", "text": "Yes."},
                         {"start": 0.5, "end": 1.8, "speaker": "1", "text": "Yes. Preserve the final word."}],
            "words": [{"start": 0.1, "end": 0.5, "speaker": "0", "word": "Yes."},
                      {"start": 0.5, "end": 0.8, "speaker": "1", "word": "Yes."},
                      {"start": 0.8, "end": 1.0, "speaker": "1", "word": "Preserve"},
                      {"start": 1.0, "end": 1.2, "speaker": "1", "word": "the"},
                      {"start": 1.2, "end": 1.5, "speaker": "1", "word": "final"},
                      {"start": 1.5, "end": 1.8, "speaker": "1", "word": "word."}],
            "segment_timestamp_source": "native", "word_timestamp_source": "forced_alignment",
            "alignment_status": "aligned", "unaligned_words": 0, "incomplete": False,
            "inference_provenance": {"source": "test graph placement verification",
                                     "revision": "test-pinned-revision",
                                     "audio_encoder": component, "text_decoder": dict(component)}}


@contextmanager
def server(value, status=200):
    payload = json.dumps(value).encode()
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    listener = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=listener.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{listener.server_port}", received, payload
    finally:
        listener.shutdown()
        listener.server_close()
        thread.join()


class RevisionSelectionTests(unittest.TestCase):
    def test_selected_model_uses_exact_mapping_before_legacy_default(self):
        environment = {"CALL_DIARIZE_ASR_REVISION": "legacy-nvidia",
                       "CALL_DIARIZE_ASR_MODEL_REVISIONS": json.dumps({
                           "nemotron-3.5-transcribe": "current-nvidia",
                           "vibevoice-asr": "microsoft-mean-aotriton",
                           "vibevoice-asr-streaming-7b": "microsoft-eager-sample42"})}
        self.assertEqual(configured_revision("nemotron-3.5-transcribe", None, environment), "current-nvidia")
        self.assertEqual(configured_revision("vibevoice-asr", None, environment), "microsoft-mean-aotriton")
        self.assertEqual(configured_revision("vibevoice-asr-streaming-7b", None, environment), "microsoft-eager-sample42")

    def test_only_nvidia_can_use_historical_single_revision(self):
        environment = {"CALL_DIARIZE_ASR_REVISION": "legacy-nvidia"}
        self.assertEqual(configured_revision("nemotron-3.5-transcribe", None, environment), "legacy-nvidia")
        for model in ("vibevoice-asr", "vibevoice-asr-streaming-7b", "unknown-model"):
            with self.subTest(model=model):
                self.assertEqual(configured_revision(model, None, environment), "")

    def test_explicit_revision_and_explicit_empty_override_configuration(self):
        environment = {"CALL_DIARIZE_ASR_MODEL_REVISIONS": "invalid JSON"}
        self.assertEqual(configured_revision("vibevoice-asr", "manual-control", environment), "manual-control")
        self.assertEqual(configured_revision("vibevoice-asr", "", environment), "")

    def test_malformed_mapping_never_silently_falls_back_to_nvidia(self):
        values = ("{", "[]", "null", '{"vibevoice-asr": null}',
                  '{"vibevoice-asr": 123}', '{"vibevoice-asr": ""}',
                  '{"vibevoice-asr": "  "}', '{"": "revision"}')
        for value in values:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "MODEL_REVISIONS"):
                configured_revision("nemotron-3.5-transcribe", None,
                                    {"CALL_DIARIZE_ASR_REVISION": "legacy-nvidia",
                                     "CALL_DIARIZE_ASR_MODEL_REVISIONS": value})

    def test_parser_retains_unset_revision_for_request_time_selection(self):
        with mock.patch.dict(os.environ, {"CALL_DIARIZE_ASR_REVISION": "legacy-nvidia"}):
            args = parser().parse_args(["call", "--asr-model", "vibevoice-asr"])
        self.assertIsNone(args.asr_revision)


class GufoTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.call_dir = Path(self.temporary.name) / "call"
        self.call_dir.mkdir()
        with wave.open(str(self.call_dir / "mix.wav"), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(48000)
            handle.writeframes(b"\0\0" * 96000)
        self.source_bytes = (self.call_dir / "mix.wav").read_bytes()

    def args(self, endpoint, *extra):
        return parser().parse_args([str(self.call_dir), "--asr-backend", "gufo", "--asr-endpoint", endpoint,
                                   "--asr-revision", "test-pinned-revision", *extra])

    def execute(self, args):
        with redirect_stdout(io.StringIO()), mock.patch("call_diarize.cli.gpu_probe") as local_gpu:
            status = execute(args)
            local_gpu.assert_not_called()
            return status

    def test_changed_model_without_mapping_cannot_inherit_nvidia_publication_identity(self):
        value = response()
        value["inference_provenance"].pop("revision")
        with mock.patch.dict(os.environ, {"CALL_DIARIZE_ASR_REVISION": "legacy-nvidia",
                                         "CALL_DIARIZE_ASR_MODEL_REVISIONS": "{}"}):
            with server(value) as (endpoint, received, _):
                args = parser().parse_args([str(self.call_dir), "--asr-backend", "gufo",
                                           "--asr-endpoint", endpoint, "--asr-model", "vibevoice-asr"])
                self.assertEqual(self.execute(args), 2)
                config = load_json(self.call_dir / "gufo-candidate/asr-raw/run-config.json")
                self.assertEqual(config["configured_revision"], "")
                manifest = load_json(self.call_dir / "gufo-candidate/asr-raw/manifest.json")
                self.assertFalse(manifest["qualified"])
                with self.assertRaisesRegex(RuntimeError, "requires --asr-revision"):
                    self.execute(args)
                self.assertEqual(len(received), 1)

    def test_selected_revision_mapping_qualifies_and_mode_change_refuses_stale_cache(self):
        value = response()
        value["inference_provenance"]["revision"] = "microsoft-mean-aotriton"
        with server(value) as (endpoint, received, _):
            args = parser().parse_args([str(self.call_dir), "--asr-backend", "gufo",
                                       "--asr-endpoint", endpoint, "--asr-model", "vibevoice-asr"])
            with mock.patch.dict(os.environ, {"CALL_DIARIZE_ASR_REVISION": "legacy-nvidia",
                                             "CALL_DIARIZE_ASR_MODEL_REVISIONS": json.dumps({
                                                 "vibevoice-asr": "microsoft-mean-aotriton"})}):
                self.assertEqual(self.execute(args), 2)
                self.assertIsNone(args.asr_revision)
                config = load_json(self.call_dir / "gufo-candidate/asr-raw/run-config.json")
                self.assertEqual(config["configured_revision"], "microsoft-mean-aotriton")
            with mock.patch.dict(os.environ, {"CALL_DIARIZE_ASR_MODEL_REVISIONS": json.dumps({
                    "vibevoice-asr": "microsoft-sample-eager"})}):
                with self.assertRaisesRegex(RuntimeError, "different inputs/options"):
                    self.execute(args)
            self.assertEqual(len(received), 1)

    def test_whole_mix_http_preserves_overlapping_anonymous_speakers_and_raw_body(self):
        with server(response()) as (endpoint, received, body):
            args = self.args(endpoint)
            self.assertEqual(self.execute(args), 2)
            self.assertEqual(self.execute(args), 2)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][0], "/v1/audio/transcriptions")
        self.assertIn(self.source_bytes, received[0][1])
        self.assertIn(b'name="max_tokens"\r\n\r\n36', received[0][1])
        self.assertEqual((self.call_dir / "mix.wav").read_bytes(), self.source_bytes)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertEqual(artifact["text"], response()["text"])
        self.assertEqual(artifact["raw_model_text"], response()["raw_model_text"])
        self.assertEqual(artifact["manifest"]["schema"], 2)
        self.assertTrue(artifact["manifest"]["raw_decoder_text_available"])
        self.assertEqual(artifact["segments"], response()["segments"])
        self.assertEqual(artifact["words"], response()["words"])
        text = (output / "transcript.md").read_text()
        self.assertIn("Acoustic speaker 0", text)
        self.assertIn("Acoustic speaker 1", text)
        self.assertNotIn("Thomas", text)
        self.assertNotIn("Remote", text)
        self.assertEqual(next((output / "asr-raw").glob("attempt-*.body")).read_bytes(), body)

    def test_missing_gpu_execution_proof_stays_candidate_and_cannot_replace_legacy(self):
        value = response()
        value["inference_provenance"]["audio_encoder"]["execution_verified"] = False
        legacy = self.call_dir / "transcript.md"
        legacy.write_text("Existing final evidence")
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
            # A new canonical attempt cannot replace the earlier candidate's
            # different immutable HTTP receipt, even with --force.
            with self.assertRaisesRegex(RuntimeError, "different existing Gufo candidate"):
                self.execute(self.args(endpoint, "--gufo-output-dir", str(self.call_dir), "--force"))
        self.assertEqual(legacy.read_text(), "Existing final evidence")
        self.assertFalse((self.call_dir / "transcript.json").exists())
        manifest = load_json(self.call_dir / "gufo-candidate/asr-raw/manifest.json")
        self.assertFalse(manifest["all_inference_gpu_backed"])

    def test_partial_word_alignment_retains_all_text_and_marks_review(self):
        value = response()
        value.update(unaligned_words=4, incomplete=True, alignment_status="partial")
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        self.assertEqual(load_json(output / "transcript.json")["text"], value["text"])
        self.assertIn("Preserve the final word.", (output / "transcript.md").read_text())
        self.assertIn("4 word(s)", (output / "review-queue.md").read_text())

    def test_invalid_bounds_and_missing_timestamp_provenance_are_rejected(self):
        for field, invalid in (("start", float("nan")), ("start", -0.1), ("end", 3), ("end", 0.1)):
            value = response()
            value["segments"][0][field] = invalid
            with self.subTest(field=field, value=invalid), self.assertRaises(ValueError):
                validate_response(value, 2)
        value = response()
        del value["word_timestamp_source"]
        with self.assertRaisesRegex(ValueError, "timestamp provenance"):
            validate_response(value, 2)

    def test_native_word_points_remain_exact_and_qualified_but_activity_points_fail(self):
        value = response()
        value["words"][0]["end"] = value["words"][0]["start"]
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertEqual(artifact["words"], value["words"])
        self.assertTrue(artifact["manifest"]["qualified"])
        self.assertEqual(artifact["manifest"]["point_timestamp_words"], 1)
        self.assertIn("point timestamps (start equals end)", (output / "review-queue.md").read_text())
        value["segments"][0]["end"] = value["segments"][0]["start"]
        with self.assertRaisesRegex(ValueError, "bounds"):
            validate_response(value, 2)

    def test_segment_ids_and_bounds_clamped_to_gufo_duration_are_accepted(self):
        value = response()
        for index, segment in enumerate(value["segments"]):
            segment["id"] = index
        # One resampled frame past the duration this client read from the WAV.
        value["duration"] = value["segments"][1]["end"] = 2 + 1 / 24000
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        artifact = load_json(self.call_dir / "gufo-candidate/transcript.json")
        self.assertEqual(artifact["segments"], value["segments"])
        self.assertTrue(artifact["manifest"]["qualified"])
        for invalid in ("0", True, 1.5, None):
            value["segments"][0]["id"] = invalid
            with self.subTest(id=invalid), self.assertRaisesRegex(ValueError, "IDs must be integers"):
                validate_response(value, 2)

    def test_speech_clamped_to_the_recording_edge_is_kept_for_review(self):
        value = response()
        value["segments"][1].update(start=2.0, end=2.0)
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertEqual(artifact["text"], value["text"])
        self.assertEqual(artifact["segments"], value["segments"])
        self.assertFalse(artifact["manifest"]["qualified"])
        self.assertIn("clamped to the edge", (output / "review-queue.md").read_text())

    def test_dropped_timestamps_keep_the_text_for_review(self):
        value = response()
        value.update(segments=[], incomplete=True,
                     timestamp_failure_reason="timestamps dropped: segment 1 ends outside the audio")
        del value["words"]
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertEqual(artifact["text"], value["text"])
        self.assertFalse(artifact["manifest"]["qualified"])
        self.assertIn("timestamps dropped", (output / "review-queue.md").read_text())

    def test_structured_payload_is_digest_bound_and_resumed_tampering_is_rejected(self):
        with server(response()) as (endpoint, received, _):
            args = self.args(endpoint)
            self.assertEqual(self.execute(args), 2)
            output = self.call_dir / "gufo-candidate"
            artifact = load_json(output / "transcript.json")
            digest = artifact["manifest"]["structured_payload_sha256"]
            self.assertEqual(digest, structured_payload_sha256(artifact))
            artifact["words"][0]["speaker"] = "different speaker"
            self.assertNotEqual(digest, structured_payload_sha256(artifact))
            (output / "transcript.json").write_text(json.dumps(artifact))
            with self.assertRaisesRegex(RuntimeError, "different inputs/options"):
                self.execute(args)
            self.assertEqual(len(received), 1)

    def test_raw_decoder_text_is_digest_bound_and_never_reconstructed_from_api_text(self):
        value = response()
        value["raw_model_text"] = "<spk:9> café ``` exact raw tags\n"
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertEqual(artifact["raw_model_text"], value["raw_model_text"])
        self.assertEqual(artifact["text"], value["text"])
        self.assertIn(value["raw_model_text"], (output / "transcript.md").read_text())
        original_digest = artifact["manifest"]["structured_payload_sha256"]
        artifact["raw_model_text"] = artifact["text"]
        self.assertNotEqual(original_digest, structured_payload_sha256(artifact))

    def test_missing_raw_decoder_text_stays_candidate_and_cannot_publish(self):
        value = response()
        del value["raw_model_text"]
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
            with self.assertRaisesRegex(RuntimeError, "different existing Gufo candidate"):
                self.execute(self.args(endpoint, "--gufo-output-dir", str(self.call_dir), "--force"))
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertIsNone(artifact["raw_model_text"])
        self.assertFalse(artifact["manifest"]["raw_decoder_text_available"])
        self.assertFalse(artifact["manifest"]["qualified"])
        markdown = (output / "transcript.md").read_text()
        self.assertIn("## API transcript text", markdown)
        self.assertNotIn("## Raw model text", markdown)
        self.assertNotIn("decoder text labels", markdown)
        self.assertIn(value["text"], markdown)
        self.assertFalse((self.call_dir / "transcript.md").exists())
        for invalid in (None, 42):
            value["raw_model_text"] = invalid
            with self.assertRaisesRegex(ValueError, "raw_model_text"):
                validate_response(value, 2)

    def test_complete_silence_can_qualify_without_raw_decoder_text(self):
        value = response()
        value.update(text="", words=[], segments=[])
        del value["raw_model_text"]
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertIsNone(artifact["raw_model_text"])
        self.assertTrue(artifact["manifest"]["qualified"])
        self.assertTrue(artifact["manifest"]["lexical_output_empty"])
        self.assertFalse(artifact["manifest"]["raw_decoder_text_available"])
        self.assertEqual(artifact["manifest"]["review_reasons"], [])
        self.assertIn("model returned no lexical text", (output / "transcript.md").read_text())

    def test_config_and_same_size_same_mtime_input_mutation_cannot_reuse_evidence(self):
        with server(response()) as (endpoint, received, _):
            args = self.args(endpoint)
            self.assertEqual(self.execute(args), 2)
            with self.assertRaisesRegex(RuntimeError, "different inputs/options"):
                self.execute(self.args(endpoint, "--hotwords", "Different context"))
            audio = self.call_dir / "mix.wav"
            stat = audio.stat()
            mutated = bytearray(audio.read_bytes())
            mutated[-1] = 1
            audio.write_bytes(mutated)
            os.utime(audio, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            with self.assertRaisesRegex(RuntimeError, "different inputs/options"):
                self.execute(args)
            self.assertEqual(len(received), 1)

    def test_cancelled_request_preserves_attempt_and_can_resume_pinned_request(self):
        with server(response()) as (endpoint, received, _):
            args = self.args(endpoint)
            with mock.patch("call_diarize.gufo.request_transcription", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    self.execute(args)
            raw = self.call_dir / "gufo-candidate/asr-raw"
            attempt = next(raw.glob("attempt-*.json"))
            preserved = attempt.read_bytes()
            self.assertEqual(load_json(attempt)["error"]["type"], "KeyboardInterrupt")
            self.assertFalse((self.call_dir / "gufo-candidate/transcript.md").exists())
            self.assertEqual(self.execute(args), 2)
            self.assertEqual(attempt.read_bytes(), preserved)
            self.assertEqual(len(received), 1)

    def test_http_failure_preserves_raw_response_and_publishes_no_transcript(self):
        with server({"error": "busy"}, status=503) as (endpoint, received, body):
            with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                self.execute(self.args(endpoint))
            self.assertEqual(len(received), 1)
        raw = self.call_dir / "gufo-candidate/asr-raw"
        self.assertEqual(next(raw.glob("attempt-*.body")).read_bytes(), body)
        self.assertFalse((raw / "mix.response.json").exists())
        self.assertFalse((self.call_dir / "gufo-candidate/transcript.md").exists())

    def test_cached_response_must_still_match_raw_body(self):
        with server(response()) as (endpoint, received, _):
            args = self.args(endpoint)
            self.assertEqual(self.execute(args), 2)
            raw = self.call_dir / "gufo-candidate/asr-raw"
            cache_path = raw / "mix.response.json"
            cached = load_json(cache_path)
            cached["response"]["text"] = "Changed after inference"
            cache_path.write_text(json.dumps(cached))
            with self.assertRaisesRegex(RuntimeError, "immutable raw body"):
                self.execute(args)
            self.assertEqual(len(received), 1)

    def test_endpoint_accepts_base_v1_and_full_url(self):
        expected = "http://compute:8731/v1/audio/transcriptions"
        for value in ("http://compute:8731", "http://compute:8731/v1", expected + "/"):
            self.assertEqual(transcriptions_url(value), expected)

    def test_hour_budget_and_explicit_cap(self):
        self.assertEqual(output_token_budget(3600, None), 21624)
        self.assertEqual(output_token_budget(300, None), 1824)
        self.assertEqual(output_token_budget(300, 8192), 8192)
        # Microsoft's retained whole-meeting reference generated 7,980 tokens;
        # the NVIDIA default would truncate that valid structured output.
        self.assertGreater(output_token_budget(1049.3546875, None, "vibevoice-asr"), 7980)
        self.assertLess(output_token_budget(1049.3546875, None), 7980)
        self.assertEqual(output_token_budget(3600, None, "vibevoice-asr"), 43456)
        self.assertEqual(output_token_budget(300, 8192, "vibevoice-asr"), 8192)
        for invalid in (0, 65537):
            with self.assertRaises(ValueError):
                output_token_budget(300, invalid)

    def test_readable_word_runs_preserve_overlap_and_every_word_without_empty_activity_rows(self):
        value = response()
        value["text"] = "one two three four"
        value["raw_model_text"] = "<spk:9> one two three four"
        value["segments"] = [{"start": 0.0, "end": 1.4, "speaker": "slot:0", "text": ""},
                             {"start": 0.3, "end": 1.0, "speaker": "slot:1", "text": ""}]
        value["words"] = [{"start": 0.0, "end": 0.6, "speaker": "slot:0", "word": "one"},
                          {"start": 0.3, "end": 0.8, "speaker": "slot:1", "word": "two"},
                          {"start": 0.7, "end": 1.0, "speaker": "slot:1", "word": "three"},
                          {"start": 0.8, "end": 1.4, "speaker": "slot:0", "word": "four"}]
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        text = (output / "transcript.md").read_text()
        timed = text.split("## Timed transcript\n", 1)[1].split("## Raw model text", 1)[0]
        self.assertEqual(timed.count("**["), 3)
        for word in ("one", "two", "three", "four"):
            self.assertEqual(timed.count(word), 1)
        self.assertIn("[00:00.30–00:01.00] Acoustic slot:1:** two three", timed)
        self.assertIn("[00:00.80–00:01.40] Acoustic slot:0:** four", timed)
        self.assertNotIn("spk:9", timed)
        self.assertIn("mapping to the acoustic labels above has not been established", text)
        artifact = load_json(output / "transcript.json")
        self.assertEqual(artifact["text"], value["text"])
        self.assertEqual(artifact["segments"], value["segments"])
        self.assertEqual(artifact["words"], value["words"])

    def test_missing_unknown_and_unavailable_word_alignment_require_review(self):
        for index, speaker in enumerate((None, "unknown")):
            value = response()
            if speaker is None:
                del value["words"][0]["speaker"]
            else:
                value["words"][0]["speaker"] = speaker
            output = self.call_dir / f"unknown-{index}"
            with server(value) as (endpoint, _, _):
                self.assertEqual(self.execute(self.args(endpoint, "--gufo-output-dir", str(output))), 2)
            self.assertIn("unknown acoustic speaker", (output / "review-queue.md").read_text())
            self.assertIn("Speaker unavailable", (output / "transcript.md").read_text())
            self.assertEqual(load_json(output / "transcript.json")["words"], value["words"])
        value = response()
        value["words"] = []
        for row in value["segments"]:
            row["text"] = ""
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        self.assertIn("Word-aligned transcription is unavailable", (output / "review-queue.md").read_text())
        self.assertEqual(load_json(output / "transcript.json")["text"], value["text"])

    def test_native_utterance_timestamps_qualify_without_invented_word_times(self):
        value = response()
        value["words"] = []
        del value["word_timestamp_source"]
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertTrue(artifact["manifest"]["qualified"])
        self.assertEqual(artifact["manifest"]["transcript_granularity"], "utterance")
        self.assertEqual(artifact["words"], [])
        self.assertEqual(artifact["segments"], value["segments"])
        text = (output / "transcript.md").read_text()
        self.assertIn("Model speaker 1:** Yes. Preserve the final word.", text)
        self.assertIn("no word times are inferred", text)

    def test_coarse_utterance_bounds_do_not_qualify_as_native_timestamps(self):
        value = response()
        value.update(words=[], segment_timestamp_source="chunk_bounds")
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)

    def test_coarse_word_bounds_remain_exact_review_evidence_without_canonical_publication(self):
        value = response()
        value["word_timestamp_source"] = "chunk_bounds"
        with server(value) as (endpoint, _, body):
            args = self.args(endpoint)
            args.gufo_publish = True
            self.assertEqual(self.execute(args), 2)
        self.assertFalse((self.call_dir / "transcript.md").exists())
        self.assertFalse((self.call_dir / "transcript.json").exists())
        candidate = self.call_dir / "gufo-candidate"
        artifact = load_json(candidate / "transcript.json")
        self.assertEqual(artifact["words"], value["words"])
        self.assertEqual(artifact["manifest"]["word_timestamp_source"], "chunk_bounds")
        self.assertFalse(artifact["manifest"]["qualified"])
        self.assertIn("Word timestamps are coarse chunk bounds", (candidate / "review-queue.md").read_text())
        receipt = load_json(candidate / "asr-raw/mix.response.json")
        self.assertEqual((candidate / "asr-raw" / receipt["http"]["body_file"]).read_bytes(), body)

    def test_explicit_sound_events_keep_native_content_and_optional_speakers(self):
        value = response()
        value["words"] = []
        value["text"] += " [Footsteps]"
        event = {"start": 1.8, "end": 2.0, "text": "[Footsteps]"}
        value["segments"].append(event)
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        output = self.call_dir / "gufo-candidate"
        artifact = load_json(output / "transcript.json")
        self.assertEqual(artifact["segments"][-1], event)
        self.assertEqual(artifact["manifest"]["non_speech_event_count"], 1)
        self.assertIn("Sound event:** [Footsteps]", (output / "transcript.md").read_text())

    def test_unknown_bracketed_content_does_not_remove_speaker_review(self):
        value = response()
        value["words"] = []
        value["text"] += " [Unknown emitted words]"
        value["segments"].append({"start": 1.8, "end": 2.0, "text": "[Unknown emitted words]"})
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)

    def test_native_event_points_survive_without_admitting_point_speech(self):
        value = response()
        value["words"] = []
        value["text"] += " [Human Sounds]"
        event = {"start": 1.8, "end": 1.8, "text": "[Human Sounds]"}
        value["segments"].append(event)
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        artifact = load_json(self.call_dir / "gufo-candidate/transcript.json")
        self.assertEqual(artifact["segments"][-1], event)
        self.assertTrue(artifact["manifest"]["qualified"])
        for text, provenance in (("Actual spoken words", "native"),
                                 ("[Unknown event]", "native"),
                                 ("[Human Sounds]", "chunk_bounds")):
            value["segments"][-1] = {**event, "text": text}
            value["segment_timestamp_source"] = provenance
            with self.subTest(text=text, provenance=provenance), self.assertRaisesRegex(ValueError, "bounds"):
                validate_response(value, 2)

    def test_missing_or_duplicated_timed_lexical_output_requires_review(self):
        for index, words in enumerate((response()["words"][:-1], response()["words"] * 2)):
            value = response()
            value["words"] = words
            output = self.call_dir / f"lexical-{index}"
            with server(value) as (endpoint, _, _):
                self.assertEqual(self.execute(self.args(endpoint, "--gufo-output-dir", str(output))), 2)
            self.assertIn("conserve every decoded lexical token", (output / "review-queue.md").read_text())

    def test_overlap_can_reorder_words_without_losing_lexical_evidence(self):
        value = response()
        value["words"] = list(reversed(value["words"]))
        with server(value) as (endpoint, _, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
        self.assertEqual(load_json(self.call_dir / "gufo-candidate/transcript.json")["words"], value["words"])

    def test_revision_mismatch_is_unqualified_and_unpinned_results_are_not_reused(self):
        value = response()
        value["inference_provenance"]["revision"] = "different-service-revision"
        with server(value) as (endpoint, received, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
            manifest = load_json(self.call_dir / "gufo-candidate/asr-raw/manifest.json")
            self.assertFalse(manifest["qualified"])
            self.assertIn("service-observed revision", " ".join(manifest["review_reasons"]))
            unpinned = self.args(endpoint, "--gufo-output-dir", str(self.call_dir / "unpinned"))
            unpinned.asr_revision = ""
            self.assertEqual(self.execute(unpinned), 2)
            with self.assertRaisesRegex(RuntimeError, "requires --asr-revision"):
                self.execute(unpinned)
            self.assertEqual(len(received), 2)

    def test_configured_production_publication_requires_qualification_and_explicit_directory_wins(self):
        with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
            with server(response()) as (endpoint, _, _):
                self.assertEqual(self.execute(self.args(endpoint)), 0)
        self.assertTrue((self.call_dir / "transcript.md").is_file())
        manifest = load_json(self.call_dir / "asr-raw-gufo/manifest.json")
        self.assertTrue(manifest["qualified"])
        self.assertEqual(manifest["source"]["path"], "mix.wav")
        self.assertFalse((self.call_dir / "asr-raw").exists())

        other = self.call_dir / "explicit-research"
        with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
            with server(response()) as (endpoint, _, _):
                self.assertEqual(self.execute(self.args(endpoint, "--gufo-output-dir", str(other))), 2)
        self.assertTrue((other / "asr-raw/manifest.json").is_file())

    def test_production_publication_never_creates_lexical_outputs_for_partial_or_cpu_results(self):
        for index, field in enumerate(("incomplete", "cpu_fallback")):
            value = response()
            if field == "incomplete":
                value["incomplete"] = True
            else:
                value["inference_provenance"]["text_decoder"]["cpu_fallback"] = True
            # Each immutable failed attempt has its own source directory.
            if index:
                self.call_dir = self.call_dir.parent / "another-call"
                self.call_dir.mkdir()
                (self.call_dir / "mix.wav").write_bytes(self.source_bytes)
            with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
                with server(value) as (endpoint, _, _):
                    self.assertEqual(self.execute(self.args(endpoint)), 2)
            self.assertFalse((self.call_dir / "transcript.md").exists())
            self.assertFalse((self.call_dir / "transcript.json").exists())
            candidate = self.call_dir / "gufo-candidate"
            self.assertTrue((candidate / "transcript.md").is_file())
            self.assertFalse(load_json(candidate / "transcript.json")["manifest"]["qualified"])

    def test_pinned_evidence_can_resume_after_remote_scratch_directory_changes(self):
        with server(response()) as (endpoint, received, _):
            self.assertEqual(self.execute(self.args(endpoint)), 2)
            relocated = self.call_dir.parent / "new-compute-scratch"
            shutil.copytree(self.call_dir, relocated)
            self.call_dir = relocated
            self.assertEqual(self.execute(self.args(endpoint)), 2)
            self.assertEqual(len(received), 1)

    def speakerless_response(self):
        value = response()
        value["words"] = []
        value["segments"].append({"start": 1.8, "end": 1.9, "text": "[Unintelligible Speech]"})
        value["text"] += " [Unintelligible Speech]"
        value["raw_model_text"] += " [Unintelligible Speech]"
        return value

    def canonical_snapshot(self):
        original = {"transcript.md": b"Original canonical transcript\n",
                    "review-queue.md": b"Original canonical review\n",
                    "transcript.json": b'{"original": true}\n'}
        for name, payload in original.items():
            (self.call_dir / name).write_bytes(payload)
        return original

    def assert_canonical_snapshot(self, original):
        for name, payload in original.items():
            self.assertEqual((self.call_dir / name).read_bytes(), payload)
        self.assertEqual((self.call_dir / "mix.wav").read_bytes(), self.source_bytes)

    def test_unqualified_canonical_retains_exact_selected_raw_evidence_as_candidate(self):
        original = self.canonical_snapshot()
        with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
            with server(self.speakerless_response()) as (endpoint, received, body):
                args = self.args(endpoint)
                self.assertEqual(self.execute(args), 2)
                self.assertEqual(self.execute(args), 2)
                self.assertEqual(len(received), 1)
        self.assert_canonical_snapshot(original)
        candidate = self.call_dir / "gufo-candidate"
        retained = load_json(candidate / "transcript.json")
        self.assertFalse(retained["manifest"]["qualified"])
        self.assertIn("no speaker attribution", " ".join(retained["manifest"]["review_reasons"]))
        self.assertNotIn("speaker", retained["segments"][-1])
        self.assertIn("[Unintelligible Speech]", (candidate / "transcript.md").read_text())
        self.assertIn("Speaker unavailable", (candidate / "transcript.md").read_text())
        canonical_raw = self.call_dir / "asr-raw-gufo"
        candidate_raw = candidate / "asr-raw"
        body_name = retained["manifest"]["http"]["body_file"]
        self.assertEqual((candidate_raw / body_name).read_bytes(), body)
        selected = {"run-config.json", "mix.response.json", body_name}
        self.assertEqual({entry.name for entry in candidate_raw.iterdir()}, selected | {"manifest.json"})
        for name in selected:
            self.assertEqual((candidate_raw / name).read_bytes(), (canonical_raw / name).read_bytes())

    def test_conflicting_candidate_is_refused_before_any_copy_even_with_force(self):
        original = self.canonical_snapshot()
        candidate = self.call_dir / "gufo-candidate"
        candidate.mkdir()
        (candidate / "transcript.md").write_bytes(b"Another candidate\n")
        with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
            with server(self.speakerless_response()) as (endpoint, _, _):
                with self.assertRaisesRegex(RuntimeError, "different existing Gufo candidate"):
                    self.execute(self.args(endpoint, "--force"))
        self.assert_canonical_snapshot(original)
        self.assertEqual((candidate / "transcript.md").read_bytes(), b"Another candidate\n")
        self.assertFalse((candidate / "asr-raw").exists())
        self.assertFalse((candidate / "transcript.json").exists())

    def test_candidate_conflict_after_raw_copy_is_not_overwritten_by_canonical_force(self):
        from call_diarize.gufo import _copy_candidate_evidence
        original = self.canonical_snapshot()
        candidate = self.call_dir / "gufo-candidate"

        def competing_writer(*args):
            _copy_candidate_evidence(*args)
            (candidate / "transcript.md").write_bytes(b"Concurrent candidate\n")

        with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
            with server(self.speakerless_response()) as (endpoint, _, _):
                with mock.patch("call_diarize.gufo._copy_candidate_evidence", side_effect=competing_writer):
                    with self.assertRaisesRegex(RuntimeError, "refusing to overwrite existing file"):
                        self.execute(self.args(endpoint, "--force"))
        self.assert_canonical_snapshot(original)
        self.assertEqual((candidate / "transcript.md").read_bytes(), b"Concurrent candidate\n")

    def test_partial_candidate_render_failure_never_changes_canonical_outputs(self):
        from call_diarize.gufo import write_text_final
        original = self.canonical_snapshot()
        writes = []

        def interrupted(path, text, force):
            writes.append(path)
            if len(writes) == 2:
                raise OSError("simulated interrupted candidate pair")
            return write_text_final(path, text, force)

        with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
            with server(self.speakerless_response()) as (endpoint, received, body):
                args = self.args(endpoint)
                with mock.patch("call_diarize.gufo.write_text_final", side_effect=interrupted):
                    with self.assertRaisesRegex(OSError, "interrupted candidate"):
                        self.execute(args)
                self.assert_canonical_snapshot(original)
                self.assertEqual(self.execute(args), 2)
                self.assertEqual(len(received), 1)
        self.assert_canonical_snapshot(original)
        candidate = self.call_dir / "gufo-candidate"
        receipt = load_json(candidate / "asr-raw/mix.response.json")
        self.assertEqual((candidate / "asr-raw" / receipt["http"]["body_file"]).read_bytes(), body)

    def test_actual_dispatch_returns_unqualified_canonical_candidate_without_publishing(self):
        source = os.environ.get("CALL_DIARIZE_REMOTE_SCRIPT", str(
            Path(__file__).resolve().parents[3] / "home/dot_local/bin/call-diarize-remote"))
        dispatch = types.ModuleType("candidate_dispatch")
        dispatch.__file__ = source
        importlib.machinery.SourceFileLoader(dispatch.__name__, source).exec_module(dispatch)
        original = self.canonical_snapshot()
        remote = self.call_dir.parent / "compute-copy"
        commands = []

        with server(self.speakerless_response()) as (endpoint, _, body):
            def run(command, *, check):
                self.assertTrue(check)
                commands.append(command)
                if command[0] == "rsync" and command[-2] == str(self.call_dir) + "/":
                    shutil.copytree(self.call_dir, remote)
                elif command[0] == "fleet-exec":
                    args = self.args(endpoint)
                    args.call_dir = remote
                    args.gufo_publish = True
                    status = self.execute(args)
                    self.assertEqual(status, 2)
                    raise subprocess.CalledProcessError(status, command)
                elif command[0] == "rsync" and command[-1] == str(self.call_dir) + "/":
                    shutil.copytree(remote, self.call_dir, dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns("mix.wav", "near.wav", "far.wav"))
                elif command[-2].endswith("/recording-transcript-stage"):
                    self.fail("an unqualified candidate must not invoke the NAS publisher")

            with self.assertRaises(subprocess.CalledProcessError) as raised:
                dispatch.dispatch(self.call_dir, ["--asr-backend", "gufo"], run)
            self.assertEqual(raised.exception.returncode, 2)
        self.assert_canonical_snapshot(original)
        self.assertEqual([command[0] for command in commands], ["ssh", "rsync", "fleet-exec", "rsync", "ssh"])
        candidate = self.call_dir / "gufo-candidate"
        receipt = load_json(candidate / "asr-raw/mix.response.json")
        self.assertEqual((candidate / "asr-raw" / receipt["http"]["body_file"]).read_bytes(), body)
        self.assertIn("no speaker attribution", " ".join(load_json(candidate / "transcript.json")["manifest"]["review_reasons"]))

    def test_default_qualified_candidate_dispatch_never_publishes_stale_legacy_completion(self):
        source = os.environ.get("CALL_DIARIZE_REMOTE_SCRIPT", str(
            Path(__file__).resolve().parents[3] / "home/dot_local/bin/call-diarize-remote"))
        dispatch = types.ModuleType("qualified_candidate_dispatch")
        dispatch.__file__ = source
        importlib.machinery.SourceFileLoader(dispatch.__name__, source).exec_module(dispatch)
        original = self.canonical_snapshot()
        legacy = self.call_dir / "asr-raw"
        legacy.mkdir()
        (legacy / "manifest.json").write_text(json.dumps({
            "schema": 1, "all_inference_gpu_backed": True,
            "asr_model": "VibeVoice-ASR-Streaming-7B"}))
        remote = self.call_dir.parent / "qualified-compute-copy"
        commands = []
        with server(response()) as (endpoint, _, body):
            def run(command, *, check):
                self.assertTrue(check)
                commands.append(command)
                if command[0] == "rsync" and command[-2] == str(self.call_dir) + "/":
                    shutil.copytree(self.call_dir, remote)
                elif command[0] == "fleet-exec":
                    args = self.args(endpoint)
                    args.call_dir = remote
                    args.gufo_publish = False
                    status = self.execute(args)
                    self.assertEqual(status, 2)
                    raise subprocess.CalledProcessError(status, command)
                elif command[0] == "rsync" and command[-1] == str(self.call_dir) + "/":
                    shutil.copytree(remote, self.call_dir, dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns("mix.wav", "near.wav", "far.wav"))
                elif command[-2].endswith("/recording-transcript-stage"):
                    self.fail("a qualified candidate must not publish the older legacy completion")

            with self.assertRaises(subprocess.CalledProcessError) as raised:
                dispatch.dispatch(self.call_dir, ["--asr-backend", "gufo"], run)
            self.assertEqual(raised.exception.returncode, 2)
        self.assert_canonical_snapshot(original)
        self.assertFalse((self.call_dir / "asr-raw-gufo").exists())
        self.assertEqual([command[0] for command in commands], ["ssh", "rsync", "fleet-exec", "rsync", "ssh"])
        candidate = self.call_dir / "gufo-candidate"
        self.assertTrue(load_json(candidate / "transcript.json")["manifest"]["qualified"])
        receipt = load_json(candidate / "asr-raw/mix.response.json")
        self.assertEqual((candidate / "asr-raw" / receipt["http"]["body_file"]).read_bytes(), body)

    def test_candidate_raw_receipts_require_byte_identity_even_with_force(self):
        original = self.canonical_snapshot()
        with mock.patch.dict(os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": "true"}):
            with server(self.speakerless_response()) as (endpoint, received, _):
                args = self.args(endpoint, "--force")
                self.assertEqual(self.execute(args), 2)
                candidate = self.call_dir / "gufo-candidate/asr-raw"
                cache = load_json(candidate / "mix.response.json")
                for name in ("run-config.json", "mix.response.json", cache["http"]["body_file"]):
                    path = candidate / name
                    before = path.read_bytes()
                    path.write_bytes(before + b"\n")
                    with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "different existing Gufo candidate evidence"):
                        self.execute(args)
                    self.assertEqual(path.read_bytes(), before + b"\n")
                    path.write_bytes(before)
                self.assertEqual(len(received), 1)
        self.assert_canonical_snapshot(original)

    def test_automatic_candidate_cannot_be_a_symlink_to_canonical_directory(self):
        original = self.canonical_snapshot()
        (self.call_dir / "gufo-candidate").symlink_to(self.call_dir, target_is_directory=True)
        with server(self.speakerless_response()) as (endpoint, received, _):
            for publication in ("true", "false"):
                with self.subTest(publication=publication), mock.patch.dict(
                        os.environ, {"CALL_DIARIZE_GUFO_PUBLISH": publication}):
                    with self.assertRaisesRegex(RuntimeError, "symlinked Gufo candidate"):
                        self.execute(self.args(endpoint, "--force"))
            self.assertEqual(len(received), 1)
        self.assert_canonical_snapshot(original)


if __name__ == "__main__":
    unittest.main()
