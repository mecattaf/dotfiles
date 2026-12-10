"""CPU lifecycle/identity checks; mocks do not qualify real GPU execution."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import precision_http_pair as driver

CLIENT = Path(__file__).resolve().parents[2] / "pkgs/call-diarize"
sys.path.insert(0, str(CLIENT))
import call_diarize.gufo


def put(path, value):
    path.write_text(json.dumps(value))


class PairDriverTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.model = self.root / "control.gguf"
        self.encoder = self.root / "encoder.gguf"
        self.model.write_bytes(b"mock model; not real GGUF")
        self.encoder.write_bytes(b"mock encoder")
        self.model.chmod(0o444)
        self.encoder.chmod(0o444)
        source = {"status": "complete", "phase": "q8", "output_sha256": driver.sha256(self.model),
                  "encoder_sha256": driver.sha256(self.encoder), "output_bytes": self.model.stat().st_size,
                  "checkpoint_id": "same-source-pair", "tensor_count": 1,
                  "tensor_type_counts": {"Q8_0": 1}, "source": {"revision": "pinned"},
                  "source_files": [{"path": "model.safetensors", "oid": "source-sha"}]}
        self.source = self.root / "source.json"
        self.archive = self.root / "archive.json"
        self.header = self.root / "header.json"
        put(self.source, source)
        put(self.archive, {"source_receipt_sha256": driver.sha256(self.source),
                          "sha256": source["output_sha256"], "bytes": source["output_bytes"],
                          "name": self.model.name, "checkpoint_id": source["checkpoint_id"],
                          "encoder_sha256": source["encoder_sha256"], "verification_scope": "CPU mock"})
        put(self.header, [{"path": str(self.model), "metadata": {
            "nemo_speech.checkpoint_id": "same-source-pair", "nemo_speech.speech_model": self.encoder.name},
            "tensor_count": 1, "tensor_type_counts": {"Q8_0": 1}}])
        self.args = SimpleNamespace(model=self.model, source_receipt=self.source,
                                    archive_receipt=self.archive, header_receipt=self.header,
                                    decoder_precision="Q8_0")

    def test_bad_archive_digest_stops_before_server(self):
        archive = json.loads(self.archive.read_text())
        archive["sha256"] = "wrong"
        put(self.archive, archive)
        with self.assertRaises(AssertionError):
            driver.artifact_identity(self.args)

    def test_bad_native_pair_stops_before_server(self):
        header = json.loads(self.header.read_text())
        header[0]["metadata"]["nemo_speech.checkpoint_id"] = "different"
        put(self.header, header)
        with self.assertRaises(AssertionError):
            driver.artifact_identity(self.args)

    def test_one_owned_server_serves_two_distinct_fixture_caches(self):
        binary = self.root / "binary"
        binary.write_bytes(b"mock executable")
        audio = self.root / "audio.wav"
        with wave.open(str(audio), "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            stream.writeframes(b"\0\0" * 16000)
        outputs = [self.root / "first", self.root / "second"]
        session = self.root / "session"
        client_receipt = self.root / "client.files.json"
        put(client_receipt, {str(path.relative_to(CLIENT)): driver.sha256(path) for path in CLIENT.rglob("*")
                             if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"})
        argv = ["precision_http_pair.py", "--binary", str(binary), "--model", str(self.model),
                "--source-receipt", str(self.source), "--archive-receipt", str(self.archive),
                "--header-receipt", str(self.header), "--client-source", str(CLIENT),
                "--client-receipt", str(client_receipt),
                "--session-output", str(session), "--decoder-precision", "Q8_0"]
        for index, output in enumerate(outputs):
            argv += ["--fixture", f"mock-{index}", str(audio), str(output)]
        calls = []
        def execute(options, prompt):
            calls.append(options)
            self.assertEqual(prompt, "")
            self.assertIn("source=source-sha", options.asr_revision)
            raw = options.call_dir / "asr-raw-gufo"
            raw.mkdir()
            value = {"text": "hi", "segments": [{"start": 0, "end": .5,
                      "speaker": "slot:0", "text": ""}], "words": [{"start": 0,
                      "end": .5, "speaker": "slot:0", "word": "hi"}],
                     "segment_timestamp_source": "native", "word_timestamp_source": "forced_alignment"}
            put(raw / "mix.response.json", {"response": value,
                "http": {"wall_seconds": .01}, "request": {"max_tokens": 30}})
            put(raw / "manifest.json", {"qualified": True})
            return 0
        server = unittest.mock.Mock(returncode=-15)
        server.poll.return_value = None
        ready = unittest.mock.MagicMock()
        ready.__enter__.return_value.status = 200
        with patch.object(sys, "argv", argv), patch.object(driver.subprocess, "Popen", return_value=server) as spawn, \
                patch.object(driver.urllib.request, "urlopen", return_value=ready), \
                patch.object(driver, "memory_capacity", return_value={"scope": "CPU mock"}), \
                patch.object(call_diarize.gufo, "execute", side_effect=execute):
            driver.main()
        self.assertEqual(spawn.call_count, 1)
        self.assertEqual(len(calls), 2)
        server.terminate.assert_called_once()
        receipts = [json.loads((output / "receipt.json").read_text()) for output in outputs]
        self.assertEqual([row["server_reused"] for row in receipts], [False, True])
        self.assertNotEqual(calls[0].call_dir, calls[1].call_dir)
        self.assertEqual(receipts[0]["configured_revision"], receipts[1]["configured_revision"])


if __name__ == "__main__":
    unittest.main()
