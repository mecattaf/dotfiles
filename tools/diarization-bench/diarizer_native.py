#!/usr/bin/env python3
"""Frozen native Nemotron-3 reference through the installed C diarization ABI.

Run only on compute under the shared GPU lock. Requires our matching ABI3
headers/library with strict actual scheduled-operation checks. No ASR,
speaker count, download or retry runs here.
"""
import argparse
from array import array
import ctypes as C
import hashlib
import json
import math
from pathlib import Path
import platform
import resource
import sys
import time
import traceback
import wave

SOURCE = "abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8"
CHECKPOINT = "52a432672732425e4c19765b9fec9b5810e6f4ba"
GEOMETRY = dict(chunk_frames=340, right_context_frames=40, left_context_frames=0,
                fifo_frames=40, spkcache_frames=264, update_period_frames=300)


class ModelConfig(C.Structure):
    _fields_ = [("size", C.c_size_t), ("model_path", C.c_char_p), ("gpu", C.c_int32),
                ("preset", C.c_char_p)] + [(key, C.c_int32) for key in GEOMETRY] + [
                    ("require_gpu_compute", C.c_bool)]


class Segment(C.Structure):
    _fields_ = [("start_time", C.c_double), ("end_time", C.c_double), ("speaker", C.c_int32)]


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, value):
    with Path(path).open("x") as out:
        json.dump(value, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")
    Path(path).chmod(0o444)


def threshold_segments(probabilities, speakers, frame_seconds, duration):
    """Fixed >0.5 activity, preserving simultaneous speakers; no smoothing."""
    rows = []
    frames = len(probabilities) // speakers
    for speaker in range(speakers):
        start = None
        for frame in range(frames + 1):
            active = frame < frames and probabilities[frame * speakers + speaker] > 0.5
            if active and start is None:
                start = frame
            elif not active and start is not None:
                begin, end = start * frame_seconds, min(frame * frame_seconds, duration)
                if begin < end:
                    rows.append(dict(start=begin, end=end, speaker=f"nemo3:{speaker}"))
                start = None
    return sorted(rows, key=lambda row: (row["start"], row["end"], row["speaker"]))


def bind(library):
    lib = C.CDLL(str(library))
    declarations = {
        "nemo_speech_asr_sdk_abi_version": ([], C.c_uint32),
        "nemo_speech_asr_last_error": ([], C.c_char_p),
        "nemo_speech_diar_create": ([C.POINTER(ModelConfig), C.POINTER(C.c_void_p)], C.c_int),
        "nemo_speech_diar_destroy": ([C.c_void_p], None),
        "nemo_speech_diar_num_speakers": ([C.c_void_p], C.c_int32),
        "nemo_speech_diar_gpu_backend": ([C.c_void_p], C.c_char_p),
        "nemo_speech_diar_gpu_device": ([C.c_void_p], C.c_char_p),
        "nemo_speech_diar_gpu_execution_verified": ([C.c_void_p], C.c_bool),
        "nemo_speech_diar_verified_gpu_nodes": ([C.c_void_p], C.c_uint64),
        "nemo_speech_diar_seconds_per_frame": ([C.c_void_p], C.c_double),
        "nemo_speech_diar_stream_open": ([C.c_void_p, C.POINTER(C.c_void_p)], C.c_int),
        "nemo_speech_diar_stream_push_f32": ([C.c_void_p, C.POINTER(C.c_float), C.c_size_t, C.c_int32], C.c_int),
        "nemo_speech_diar_stream_finish": ([C.c_void_p], C.c_int),
        "nemo_speech_diar_stream_close": ([C.c_void_p], None),
        "nemo_speech_diar_frame_count": ([C.c_void_p], C.c_int64),
        "nemo_speech_diar_frame_probs_start": ([C.c_void_p], C.c_int64),
        "nemo_speech_diar_frame_probs": ([C.c_void_p, C.POINTER(C.c_float), C.c_size_t], C.c_int),
        "nemo_speech_diar_segments": ([C.c_void_p, C.c_void_p, C.POINTER(Segment), C.c_size_t, C.POINTER(C.c_size_t)], C.c_int),
    }
    for name, (arguments, result) in declarations.items():
        function = getattr(lib, name)
        function.argtypes, function.restype = arguments, result
    if lib.nemo_speech_asr_sdk_abi_version() != 3:
        raise RuntimeError("this benchmark requires the installed SDK ABI3")
    return lib


def run(args):
    args.output_dir.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    result = dict(schema_version=1, fixture_id=args.fixture_id,
                  model="nvidia/Nemotron-3-Diarization:native:" + args.precision,
                  status="failed", timing_kind="native", produces_text=False,
                  audio_duration=0, covered_until=0, segments=[], runtime={
                      "argv": sys.argv, "adapter_sha256": sha256(__file__),
                      "python": sys.executable, "libc": platform.libc_ver(),
                      "sdk_source": SOURCE, "checkpoint_revision": CHECKPOINT,
                      "library": str(args.library.resolve()), "library_sha256": sha256(args.library),
                      "model_path": str(args.model.resolve()), "gguf_sha256": sha256(args.model),
                      "geometry": GEOMETRY, "gpu_requested": 0,
                      "strict_execution_verified": False,
                      "require_gpu_compute": True})
    runtime = result["runtime"]
    model, stream = C.c_void_p(), C.c_void_p()
    lib = None
    try:
        if sys.byteorder != "little":
            raise RuntimeError("posterior binary receipt requires little-endian host")
        with wave.open(str(args.audio), "rb") as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (16000, 1, 2):
                raise ValueError("native benchmark requires canonical mono16k PCM16 fixture")
            samples = array("h", source.readframes(source.getnframes()))
        audio = array("f", (value / 32768.0 for value in samples))
        result["audio_duration"] = len(audio) / 16000
        runtime["audio_sha256"] = sha256(args.audio)
        lib = bind(args.library)

        def check(status):
            if status:
                message = lib.nemo_speech_asr_last_error()
                raise RuntimeError(f"native C diar status{status}: {message.decode() if message else ''}")

        config = ModelConfig(size=C.sizeof(ModelConfig), model_path=str(args.model.resolve()).encode(),
                             gpu=0, preset=None, require_gpu_compute=True, **GEOMETRY)
        load = time.monotonic()
        check(lib.nemo_speech_diar_create(C.byref(config), C.byref(model)))
        runtime["load_seconds"] = time.monotonic() - load
        speakers = lib.nemo_speech_diar_num_speakers(model)
        frame_seconds = lib.nemo_speech_diar_seconds_per_frame(model)
        if speakers != 8 or not math.isfinite(frame_seconds) or abs(frame_seconds - 0.01) > 1e-6:
            raise RuntimeError("model is not the expected8speaker/high-resolution V3 checkpoint")
        compute = time.monotonic()
        check(lib.nemo_speech_diar_stream_open(model, C.byref(stream)))
        audio_view = (C.c_float * len(audio)).from_buffer(audio)
        check(lib.nemo_speech_diar_stream_push_f32(stream, audio_view, len(audio), 16000))
        check(lib.nemo_speech_diar_stream_finish(stream))
        runtime["inference_wall_seconds"] = time.monotonic() - compute
        runtime["strict_execution_verified"] = bool(lib.nemo_speech_diar_gpu_execution_verified(stream))
        runtime["verified_gpu_nodes"] = lib.nemo_speech_diar_verified_gpu_nodes(stream)
        runtime["backend"] = lib.nemo_speech_diar_gpu_backend(model).decode()
        runtime["device"] = lib.nemo_speech_diar_gpu_device(model).decode()
        if not runtime["strict_execution_verified"] or not runtime["verified_gpu_nodes"]:
            raise RuntimeError("actual strict neural GPU execution proof is absent")
        frames = lib.nemo_speech_diar_frame_count(stream)
        base = lib.nemo_speech_diar_frame_probs_start(stream)
        if base != 0:
            raise RuntimeError("benchmark must retain complete posterior history; compaction occurred")
        if frames <= 0 or abs(frames * frame_seconds - result["audio_duration"]) > 0.02:
            raise RuntimeError("native posterior does not cover the complete fixture")
        probabilities = (C.c_float * (frames * speakers))()
        check(lib.nemo_speech_diar_frame_probs(stream, probabilities, len(probabilities)))
        if not all(math.isfinite(value) and 0 <= value <= 1 for value in probabilities):
            raise RuntimeError("invalid native frame probabilities")
        binary = args.output_dir / "posteriors.f32"
        with binary.open("xb") as out:
            out.write(bytes(probabilities))
        binary.chmod(0o444)
        result["posterior"] = dict(file=binary.name, sha256=sha256(binary),
                                   dtype="float32-le", frames=frames, base_frame=base,
                                   speakers=speakers, frame_seconds=frame_seconds)
        count = C.c_size_t()
        check(lib.nemo_speech_diar_segments(stream, None, None, 0, C.byref(count)))
        segments = (Segment * count.value)()
        check(lib.nemo_speech_diar_segments(stream, None, segments, count.value, C.byref(count)))
        duration = result["audio_duration"]
        for segment in segments:
            start, end = max(0, segment.start_time), min(duration, segment.end_time)
            if not all(math.isfinite(value) for value in (start, end)) or not 1 <= segment.speaker <= speakers:
                raise RuntimeError("invalid native activity segment")
            if start < end:
                result["segments"].append(dict(start=start, end=end, speaker=f"nemo3:{segment.speaker - 1}"))
        runtime["postprocessing"] = "native library default CallHome hysteresis/pad/min-duration"
        runtime["postprocessing_parameters"] = dict(onset=0.641, offset=0.561, pad_onset=0.229,
                                                    pad_offset=0.079, min_duration_on=0.511, min_duration_off=0.296)
        result.update(status="complete", covered_until=duration)
        fixed = {**result, "segments": threshold_segments(probabilities, speakers, frame_seconds, duration),
                 "runtime": {**runtime, "postprocessing": "fixed >0.5; no padding or duration filtering",
                             "postprocessing_parameters": {"threshold": 0.5}}}
        write_json(args.output_dir / "result-threshold05.json", fixed)
    except Exception as error:
        result["error"] = dict(type=type(error).__name__, message=str(error), traceback=traceback.format_exc())
    finally:
        if lib and stream:
            lib.nemo_speech_diar_stream_close(stream)
        if lib and model:
            lib.nemo_speech_diar_destroy(model)
        runtime.update(process_wall_seconds=time.monotonic() - started,
                       peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        write_json(args.output_dir / "result.json", result)
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--fixture-id", required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--precision", choices=("F32", "Q8_0"), required=True)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    raise SystemExit(run(parser.parse_args()))
