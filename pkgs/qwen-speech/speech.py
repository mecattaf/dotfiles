"""Read text aloud in Tom's voice: Gufo speaks on the Strix, PipeWire plays here."""

import argparse
import contextlib
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
import wave

MAX_TEXT_BYTES = 65536
CHUNK_CHARS = 400
MAX_CHUNK_TOKENS = 512
MAX_CHUNK_PCM_BYTES = MAX_CHUNK_TOKENS * 1920 * 2
MODEL = "qwen3-tts-12hz-1.7b-base"
VOICE = "k2so"


def log(message):
    print("qwen-speech: " + message, file=sys.stderr, flush=True)


def runtime():
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "qwen-speech"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def endpoint():
    return urllib.parse.urlsplit(os.environ["LOCAL_MODEL_ENDPOINT"])


@contextlib.contextmanager
def lock(name):
    with (runtime() / name).open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("speech is busy; stop the current reading before starting another")
        yield handle


def chunks(text, limit=CHUNK_CHARS):
    """Partition without adding, dropping or rewriting text, including whitespace."""
    while len(text) > limit:
        window = text[:limit]
        ends = list(re.finditer(r"[.!?][\"')]*\s+|\n+", window))
        cut = ends[-1].end() if ends else 0
        if cut < limit // 3:
            spaces = list(re.finditer(r"\s+", window))
            cut = spaces[-1].end() if spaces else limit
        yield text[:cut]
        text = text[cut:]
    if text:
        yield text


def read_text(args):
    if getattr(args, "text", None):
        raw = " ".join(args.text).encode("utf-8")
    elif getattr(args, "file", None):
        with open(args.file, "rb") as source:
            raw = source.read(MAX_TEXT_BYTES + 1)
    else:
        raw = sys.stdin.buffer.read(MAX_TEXT_BYTES + 1)
    if len(raw) > MAX_TEXT_BYTES:
        raise ValueError("text exceeds 64 KiB; split the document")
    text = raw.decode("utf-8")
    if not text.strip() or "\0" in text:
        raise ValueError("expected nonempty UTF-8 text without NUL bytes")
    return text


@contextlib.contextmanager
def request(path, body, timeout=1200):
    # The proxy answers only once the model is loaded, so allow a cold start.
    server = endpoint()
    connection = http.client.HTTPConnection(server.hostname, server.port, timeout=timeout)
    try:
        connection.request("POST", path, body=json.dumps(body).encode(),
                           headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            detail = response.read(4096).decode(errors="replace")
            raise RuntimeError(f"TTS HTTP {response.status}: {detail}")
        yield response
    finally:
        connection.close()


def terminate(child):
    if child is None or child.poll() is not None:
        return
    child.terminate()
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=5)


def synthesize(text):
    """Yield 24 kHz mono PCM16. Closing the generator cancels the request."""
    started = time.monotonic()
    received = 0
    for part in chunks(text):
        if not part.strip():
            continue
        with request("/v1/audio/speech", {"model": MODEL, "input": part, "voice": VOICE,
                     "response_format": "pcm", "max_new_tokens": MAX_CHUNK_TOKENS}) as response:
            if response.getheader("Content-Type", "").split(";")[0] != "audio/pcm":
                raise RuntimeError("Gufo returned something other than PCM")
            chunk_bytes = 0
            while block := response.read1(4096):
                if not received:
                    log(f"first audio after {time.monotonic() - started:.3f}s")
                received += len(block)
                chunk_bytes += len(block)
                if chunk_bytes >= MAX_CHUNK_PCM_BYTES:
                    raise RuntimeError("speech chunk reached the 512-token output cap; reading is incomplete")
                yield block
            if getattr(response, "length", None) not in (None, 0):
                raise RuntimeError("Gufo closed a PCM response before its declared length")
            if not chunk_bytes or chunk_bytes % 2:
                raise RuntimeError("Gufo returned an empty or incomplete PCM chunk")
    log(f"{received / 48000:.2f}s audio in {time.monotonic() - started:.2f}s (includes playback)")


def ssh(host, command):
    if not re.fullmatch(r"[A-Za-z0-9_.@-]+", host) or host.startswith("-"):
        raise ValueError("invalid SSH host")
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2",
            host, shlex.join(command)]


def process_start(pid):
    # /proc comm can contain spaces or parentheses; starttime is field 22.
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]


def stop():
    pidfile = runtime() / "playback.json"
    if not pidfile.exists():
        log("no active playback")
        return
    record = json.loads(pidfile.read_text())
    try:
        if process_start(record["pid"]) == record["start"]:
            os.kill(record["pid"], signal.SIGTERM)
    except (FileNotFoundError, ProcessLookupError):
        pass


def speak(args):
    if args.client:
        command = ["qwen-speech", "speak"]
        if args.stop:
            command.append("--stop")
        if args.output:
            raise ValueError("--output records locally; omit --client")
        payload = None if args.stop else read_text(args).encode()
        subprocess.run(ssh(args.client, command), input=payload, check=True)
        return
    if args.stop:
        stop()
        return
    text = read_text(args)
    if not args.output and socket.gethostname() not in ("client", "strix", "strix-coordinator"):
        raise RuntimeError("playback requires a physical seat; use --client client or --output FILE.wav")
    with lock("playback.lock"):
        pidfile = runtime() / "playback.json"
        pidfile.write_text(json.dumps({"pid": os.getpid(), "start": process_start(os.getpid())}))
        player = None
        audio = synthesize(text)
        try:
            if args.output:
                # Keep a failed render as .part, never a success-looking WAV.
                target = Path(args.output)
                temporary = target.with_name(target.name + ".part")
                with wave.open(str(temporary), "wb") as recording:
                    recording.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                    for block in audio:
                        recording.writeframesraw(block)
                os.replace(temporary, target)
                log(f"wrote {target}")
            else:
                player = subprocess.Popen(["pw-cat", "--playback", "--raw", "--rate=24000",
                                           "--channels=1", "--format=s16", "--latency=100", "-"],
                                          stdin=subprocess.PIPE)
                for block in audio:
                    player.stdin.write(block)
                player.stdin.close()
                if player.wait() != 0:
                    raise RuntimeError("PipeWire playback failed")
        finally:
            audio.close()
            terminate(player)
            pidfile.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    play = sub.add_parser("speak")
    play.add_argument("text", nargs="*")
    play.add_argument("--file")
    play.add_argument("--output", help="save a WAV instead of playing")
    play.add_argument("--client", help="forward playback to this client (normally client)")
    play.add_argument("--stop", action="store_true")
    args = parser.parse_args()
    if getattr(args, "text", None) and getattr(args, "file", None):
        parser.error("use either text or --file")
    speak(args)


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        main()
    except (KeyboardInterrupt, BrokenPipeError):
        # Avoid Python flushing a broken binary stream again at interpreter exit.
        with open(os.devnull, "wb") as null:
            os.dup2(null.fileno(), sys.stdout.fileno())
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            http.client.HTTPException) as error:
        log(str(error))
        sys.exit(1)
