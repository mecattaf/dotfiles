"""Small evidence helpers for the bounded public-recording diarization pilot."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
import traceback
import wave


def arguments(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--fixture-id", required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--model-revision", help="Exact checkpoint revision recorded in the source receipt")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=("recording", "live"), default="recording")
    parser.add_argument("--paced", action="store_true", help="Replay live input at wall-clock speed")
    return parser


def load_pcm(path: Path, rate: int):
    import numpy as np

    # Keep one canonical public mono PCM16 fixture. Resampling is explicit and
    # uses ffmpeg rather than changing the model's preprocessing contract.
    with wave.open(str(path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise ValueError("benchmark input must be mono PCM16 WAV")
        source_rate = handle.getframerate()
        frames = handle.getnframes()
        raw = handle.readframes(frames)
    metadata = {"source_rate": source_rate, "model_rate": rate,
                "source_frames": frames, "audio_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    if source_rate != rate:
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path),
             "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
            capture_output=True, check=True,
        )
        raw = result.stdout
        metadata["resampler"] = "ffmpeg PCM16"
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0, frames / source_rate, metadata


def wait_for_audio(started: float, available_seconds: float, paced: bool) -> None:
    if paced:
        delay = started + available_seconds - time.monotonic()
        if delay > 0:
            time.sleep(delay)


def capture(args, model: str, timing_kind: str, run) -> int:
    if args.paced and args.mode != "live":
        raise ValueError("--paced requires --mode live")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    raw_path = args.output.with_suffix(args.output.suffix + ".raw.jsonl")
    # Both files are exclusively created. Never reuse an earlier run's evidence.
    if raw_path.exists():
        raise FileExistsError(raw_path)
    with args.output.open("x", encoding="utf-8") as destination, raw_path.open("x", encoding="utf-8") as raw:
        started = time.monotonic()
        result = {"schema_version": 1, "fixture_id": args.fixture_id,
                  "model": model, "timing_kind": timing_kind, "status": "failed",
                  "audio_duration": 0.0, "covered_until": 0.0, "segments": [],
                  "runtime": {"argv": sys.argv, "pid": os.getpid(),
                              "model_dir": str(args.model_dir.resolve()),
                              "checkpoint_revision": args.model_revision,
                              "mode": args.mode, "paced": args.paced,
                              "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "raw_events": str(raw_path),
                              "adapter_sha256": hashlib.sha256(Path(sys.argv[0]).read_bytes()).hexdigest()}}
        result["runtime"].update(python=sys.executable,
                                   installed_runtime_wrapper=os.environ.get("DIARIZATION_BENCH_RUNTIME_WRAPPER"),
                                   installed_runtime_wrapper_sha256=os.environ.get("DIARIZATION_BENCH_RUNTIME_WRAPPER_SHA256"))

        def emit(event):
            event = {"wall_seconds": time.monotonic() - started, **event}
            raw.write(json.dumps(event, ensure_ascii=False) + "\n")
            raw.flush()

        try:
            # A failed recognizer still belongs to the whole fixture. Record
            # its duration before importing any optional model dependency.
            with wave.open(str(args.audio), "rb") as source:
                result["audio_duration"] = source.getnframes() / source.getframerate()
            run(args, result, emit)
        except Exception as error:
            result["error"] = {"type": type(error).__name__, "message": str(error)}
            emit({"event": "failure", "traceback": traceback.format_exc()})
        finally:
            result["runtime"]["process_wall_seconds"] = time.monotonic() - started
            result["runtime"]["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            json.dump(result, destination, indent=2, ensure_ascii=False, allow_nan=False)
            destination.write("\n")
    return 0 if result["status"] == "complete" else 1
