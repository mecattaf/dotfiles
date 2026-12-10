#!/usr/bin/env python3
"""Bounded public-audio HTTP/WebSocket client check of native Gufo.

No model imports or inference code. Own one ephemeral native process under
the existing GPU lock/runtime isolation; preserve all wire/result evidence.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import time
import traceback
import urllib.request
import wave


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class WebSocket:
    def __init__(self, port):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buffer = b""
        key = base64.b64encode(os.urandom(16)).decode()
        request = (f"GET /v1/realtime?intent=transcription&model=vibevoice-asr-streaming-7b HTTP/1.1\r\n"
                   f"Host: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.socket.sendall(request.encode())
        while b"\r\n\r\n" not in self.buffer:
            data = self.socket.recv(65536)
            if not data:
                raise EOFError("native server closed during WebSocket upgrade")
            self.buffer += data
            if len(self.buffer) > 65536:
                raise RuntimeError("oversized WebSocket upgrade")
        header, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
        if not header.startswith(b"HTTP/1.1 101 "):
            raise RuntimeError(f"native WebSocket upgrade failed: {header!r}")
        headers = dict(line.split(b":", 1) for line in header.split(b"\r\n")[1:])
        headers = {key.lower(): value.strip() for key, value in headers.items()}
        expected = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if headers.get(b"sec-websocket-accept") != expected:
            raise RuntimeError("native WebSocket accept mismatch")

    def send(self, value, opcode=1):
        data = json.dumps(value, separators=(",", ":")).encode() if opcode == 1 else value
        length = len(data)
        header = bytes([0x80 | opcode])
        if length < 126:
            header += bytes([0x80 | length])
        elif length < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", length)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", length)
        mask = os.urandom(4)
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self.socket.sendall(header + mask + payload)

    def receive(self, timeout):
        deadline = time.monotonic() + timeout
        while True:
            if len(self.buffer) >= 2:
                first, second = self.buffer[:2]
                if second & 0x80 or not first & 0x80:
                    raise RuntimeError("unexpected masked/fragmented native server frame")
                length, offset = second & 127, 2
                if length == 126 and len(self.buffer) >= 4:
                    length, offset = struct.unpack("!H", self.buffer[2:4])[0], 4
                elif length == 127 and len(self.buffer) >= 10:
                    length, offset = struct.unpack("!Q", self.buffer[2:10])[0], 10
                elif length in (126, 127):
                    offset = None
                if offset is not None:
                    if length > 2 * 1024 * 1024:
                        raise RuntimeError("oversized native server event")
                    if len(self.buffer) >= offset + length:
                        data, self.buffer = self.buffer[offset:offset + length], self.buffer[offset + length:]
                        opcode = first & 15
                        if opcode == 9:
                            self.send(data, 10)
                            continue
                        if opcode == 8:
                            raise EOFError(f"native WebSocket closed: {data!r}")
                        if opcode != 1:
                            raise RuntimeError(f"unexpected server opcode{opcode}")
                        return json.loads(data)
            delay = deadline - time.monotonic()
            if delay <= 0 or not select.select([self.socket], [], [], delay)[0]:
                return None
            data = self.socket.recv(65536)
            if not data:
                raise EOFError("native WebSocket disconnected")
            self.buffer += data

    def close(self):
        try:
            self.send(struct.pack("!H", 1000), 8)
        finally:
            self.socket.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--gufo", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False)
    with wave.open(str(args.audio)) as source:
        if (source.getframerate(), source.getnchannels(), source.getsampwidth(), source.getnframes()) != (24000, 1, 2, 140800):
            raise ValueError("requires the pinned two-chunk mono24k PCM16 speech fixture")
        pcm = source.readframes(source.getnframes())
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    argv = [str(args.gufo), "serve", "asr", "--model", str(args.model), "--context", "65536",
            "--served-model-name", "vibevoice-asr-streaming-7b", "--host", "127.0.0.1", "--port", str(port),
            "--vibevoice-noise-seed", "42"]
    result = dict(status="failed", server_argv=argv, binary_sha256=sha(args.gufo),
                  client_sha256=sha(__file__), source_audio_sha256=sha(args.audio),
                  source_audio_unchanged=False, paced=True, audio_seconds=140800 / 24000,
                  timing_scope="WebSocket wall time begins after native server health; paced100ms packets",
                  events=[], provider="vibevoice-asr-streaming", model="vibevoice-asr-streaming-7b")
    server, client = None, None
    stdout = (args.out / "server.stdout.log").open("xb")
    stderr = (args.out / "server.stderr.log").open("xb")
    events = (args.out / "events.jsonl").open("x")
    try:
        started = time.monotonic()
        server = subprocess.Popen(argv, stdout=stdout, stderr=stderr, start_new_session=True)
        while True:
            if server.poll() is not None:
                raise RuntimeError(f"native server exited before health: {server.returncode}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            if time.monotonic() - started > 120:
                raise TimeoutError("native server health timeout")
            time.sleep(.2)
        result["server_ready_seconds"] = time.monotonic() - started
        client = WebSocket(port)
        replay = time.monotonic()
        committed = False
        deltas, completed = [], None

        def receive(timeout):
            nonlocal completed
            value = client.receive(timeout)
            if value is None:
                return None
            event = dict(wall_seconds=time.monotonic() - replay, before_commit=not committed, payload=value)
            events.write(json.dumps(event, ensure_ascii=False) + "\n")
            events.flush()
            result["events"].append(event)
            kind = value.get("type", "")
            if kind == "error" or kind.endswith(".failed"):
                raise RuntimeError(f"native realtime error: {value}")
            if kind.endswith(".delta"):
                deltas.append(value["delta"])
            if kind.endswith(".completed"):
                completed = value["transcript"]
            return value

        initial = receive(10)
        if not initial or initial.get("type") != "session.created":
            raise RuntimeError("missing native transcription session.created")
        client.send({"type": "session.update", "session": {"audio": {"input": {
            "transcription": {"language": "en", "prompt": ""}, "turn_detection": None}}}})
        while (value := receive(10)) and value.get("type") != "session.updated":
            pass
        if value is None:
            raise TimeoutError("session.update did not complete")
        replay = time.monotonic()
        for first in range(0, len(pcm), 4800):
            target = first / 2 / 24000
            while time.monotonic() - replay < target:
                receive(min(.02, target - (time.monotonic() - replay)))
            client.send({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm[first:first + 4800]).decode()})
            while receive(.001) is not None:
                pass
        # Await enough time for the first window's real incremental output;
        # committing early would make a buffered fallback indistinguishable.
        until = time.monotonic() + 30
        while not any(event["before_commit"] and event["payload"].get("type", "").endswith(".delta") for event in result["events"]):
            if time.monotonic() >= until:
                raise TimeoutError("native live path emitted no delta before commit")
            receive(.2)
        committed = True
        client.send({"type": "input_audio_buffer.commit"})
        until = time.monotonic() + 90
        while completed is None:
            if time.monotonic() >= until:
                raise TimeoutError("native live commit did not complete")
            receive(.2)
        if "".join(deltas) != completed:
            raise RuntimeError("native delta concatenation differs from completed transcript")
        result["websocket_transcript"] = completed
        result["websocket_seconds"] = time.monotonic() - replay
        result["first_delta_seconds"] = next(event["wall_seconds"] for event in result["events"]
            if event["payload"].get("type", "").endswith(".delta"))
        client.close()
        client = None
        boundary = "gufo-native-streaming-two-chunk-proof"
        body = bytearray()
        for key, value in (("model", "vibevoice-asr-streaming-7b"), ("response_format", "verbose_json"), ("max_tokens", "512")):
            body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="public-speech.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode())
        body.extend(args.audio.read_bytes())
        body.extend(f"\r\n--{boundary}--\r\n".encode())
        request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/audio/transcriptions", data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        before = time.monotonic()
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = response.read()
        (args.out / "http-response.json").write_bytes(raw)
        http = json.loads(raw)
        proof = http.get("inference_provenance", {})
        for component in ("audio_encoder", "text_decoder"):
            entry = proof.get(component, {})
            if (entry.get("execution_verified") is not True or entry.get("cpu_fallback") is not False or
                    entry.get("backend") != "hip" or entry.get("device_type") != "gpu" or not entry.get("device_name")):
                raise RuntimeError("HTTP result lacks actual native GPU execution proof")
        if http.get("incomplete") or http.get("text") != completed or not http.get("raw_model_text"):
            raise RuntimeError("HTTP evidence incomplete or differs from the same native live session")
        if http.get("segments") and http.get("segment_timestamp_source") != "chunk_bounds":
            raise RuntimeError("streaming timestamps falsely claimed native speech boundaries")
        result.update(status="complete", http_seconds=time.monotonic() - before,
                      http_inference_provenance=proof, http_timestamp_source=http.get("segment_timestamp_source"))
    except Exception as failure:
        result["error"] = dict(type=type(failure).__name__, message=str(failure), traceback=traceback.format_exc())
    finally:
        if client:
            try: client.close()
            except OSError: pass
        if server:
            result["controlled_server_termination"] = server.poll() is None
            if server.poll() is None:
                server.terminate()
                try: server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill(); server.wait()
                    result["status"] = "failed"
                    result["termination_timeout"] = True
            result["server_returncode"] = server.returncode
            if not result["controlled_server_termination"] or server.returncode not in (0, -15):
                result["status"] = "failed"
        stdout.close(); stderr.close(); events.close()
        result["source_audio_unchanged"] = sha(args.audio) == result["source_audio_sha256"]
        if not result["source_audio_unchanged"]:
            result["status"] = "failed"
        with (args.out / "result.json").open("x") as output:
            json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
    print(args.out / "result.json")
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
