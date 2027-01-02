import contextlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import wave
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "speech", Path(__file__).resolve().parents[2] / "pkgs/qwen-speech/speech.py"
)
speech = importlib.util.module_from_spec(spec)
spec.loader.exec_module(speech)


class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.tmp.name,
                                      "LOCAL_MODEL_ENDPOINT": "http://127.0.0.1:9"})
        env.start()
        self.addCleanup(env.stop)

    @contextlib.contextmanager
    def gufo(self, status=200, kind="audio/pcm", data=b"\0\0" * 100, length=None):
        """A stand-in for the speech route; yields the requests it received."""
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data) if length is None else length))
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True

            def log_message(self, *args):
                pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.dict(os.environ, {"LOCAL_MODEL_ENDPOINT": f"http://127.0.0.1:{server.server_port}"}):
                    yield seen
            finally:
                server.shutdown()
                thread.join()

    def speak(self, **options):
        speech.speak(SimpleNamespace(**{"client": None, "stop": False, "output": None, "file": None,
                                        "text": ["Exact text, Tom."], **options}))

    def test_request_names_gufos_model_and_the_one_voice(self):
        with self.gufo() as seen:
            self.assertEqual(b"".join(speech.synthesize("Hello.")), b"\0\0" * 100)
        self.assertEqual(seen, [("/v1/audio/speech", {
            "model": "qwen3-tts-12hz-1.7b-base", "voice": "k2so", "input": "Hello.",
            "response_format": "pcm", "max_new_tokens": 512})])

    def test_long_text_is_spoken_whole_and_in_order(self):
        text = "One short sentence here. " * 60
        with self.gufo() as seen:
            list(speech.synthesize(text))
        self.assertGreater(len(seen), 1)
        self.assertEqual("".join(body["input"] for _, body in seen), text)

    def test_bad_replies_are_errors(self):
        for reply, message in (
            ({"status": 503, "data": b"out of memory"}, "503.*out of memory"),
            ({"kind": "application/json"}, "other than PCM"),
            ({"length": 1000}, "declared length"),
            ({"data": b""}, "empty or incomplete"),
            ({"data": b"\0" * 3}, "empty or incomplete"),
            ({"data": b"\0" * speech.MAX_CHUNK_PCM_BYTES}, "512-token output cap"),
        ):
            with self.subTest(message), self.gufo(**reply):
                with self.assertRaisesRegex(RuntimeError, message):
                    list(speech.synthesize("Hello."))

    def test_recording_is_written_whole(self):
        target = Path(self.tmp.name) / "saved.wav"
        with self.gufo():
            self.speak(output=str(target))
        with wave.open(str(target)) as audio:
            self.assertEqual((audio.getframerate(), audio.getnchannels(), audio.getnframes()), (24000, 1, 100))

    def test_failed_recording_does_not_replace_the_previous_one(self):
        target = Path(self.tmp.name) / "saved.wav"
        target.write_bytes(b"previous successful recording")
        with self.gufo(length=1000), self.assertRaisesRegex(RuntimeError, "declared length"):
            self.speak(output=str(target))
        self.assertEqual(target.read_bytes(), b"previous successful recording")
        self.assertTrue(target.with_name(target.name + ".part").exists())
        with speech.lock("playback.lock"):
            pass

    def test_playback_gets_the_audio_and_a_stopped_player_closes_the_request(self):
        player = Mock(stdin=Mock())
        player.wait.return_value = 0
        player.poll.return_value = 0
        with self.gufo(), patch.object(speech.socket, "gethostname", return_value="client"), \
                patch.object(speech.subprocess, "Popen", return_value=player):
            self.speak()
        self.assertEqual(b"".join(call.args[0] for call in player.stdin.write.call_args_list), b"\0\0" * 100)

        closed = []

        def audio(_text):
            try:
                yield b"\0\0"
            finally:
                closed.append(True)

        player.stdin.write.side_effect = BrokenPipeError
        with patch.object(speech, "synthesize", audio), \
                patch.object(speech.socket, "gethostname", return_value="client"), \
                patch.object(speech.subprocess, "Popen", return_value=player):
            with self.assertRaises(BrokenPipeError):
                self.speak()
        self.assertEqual(closed, [True])
        with speech.lock("playback.lock"):
            pass

    def test_playback_needs_a_seat(self):
        with patch.object(speech.socket, "gethostname", return_value="nas"), \
                self.assertRaisesRegex(RuntimeError, "physical seat"):
            self.speak()

    def test_chunking_preserves_every_character(self):
        text = ('“Hello, sir.”\n\nA short pause. ' + 'éclair ' * 100 + 'last word!\n') * 4
        parts = list(speech.chunks(text))
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(0 < len(part) <= speech.CHUNK_CHARS for part in parts))

    def test_unbroken_long_input_is_bounded(self):
        text = "x" * 3000
        self.assertEqual("".join(speech.chunks(text)), text)
        self.assertTrue(all(len(part) <= 400 for part in speech.chunks(text)))

    def test_second_request_fails_without_queueing(self):
        with speech.lock("playback.lock"):
            with self.assertRaisesRegex(RuntimeError, "busy"):
                with speech.lock("playback.lock"):
                    self.fail("second request entered")
        with speech.lock("playback.lock"):
            pass

    def test_remote_arguments_cannot_be_shell_commands(self):
        with self.assertRaises(ValueError):
            speech.ssh("client;touch /tmp/bad", ["speak"])
        with self.assertRaises(ValueError):
            speech.ssh("-oProxyCommand=bad", ["speak"])
        command = speech.ssh("client", ["speak", "$(touch /tmp/bad)"])
        self.assertIn("'$(touch /tmp/bad)'", command[-1])

    def test_empty_invalid_and_oversized_inputs_fail(self):
        args = type("Args", (), {})()
        for raw in (b"  ", b"bad\0text", b"\xff", b"x" * 65537):
            with patch.object(speech.sys, "stdin", type("In", (), {"buffer": io.BytesIO(raw)})()):
                with self.assertRaises(ValueError):
                    speech.read_text(args)

    def test_stale_pid_is_not_signalled(self):
        (speech.runtime() / "playback.json").write_text(json.dumps({"pid": 1234, "start": "old"}))
        with patch.object(speech, "process_start", return_value="new"), patch.object(speech.os, "kill") as kill:
            speech.stop()
            kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
