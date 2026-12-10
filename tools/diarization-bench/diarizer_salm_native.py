#!/usr/bin/env python3
"""Encoder-only native 3.5 diagnostic; no text decoding, model changes or gold.

Retain genuine activity10 and compare fixed native activity with the SAME
library CallHome postprocessor used for the dedicated Nemotron3 model.
Run only on compute through the shared GPU lock and matching patched SDK.
"""
import argparse
from array import array
import ctypes as C
import json
import math
from pathlib import Path
import resource
import sys
import time
import traceback
import wave
from diarizer_native import Segment, sha256, write_json


class Backend(C.Structure):
    _fields_ = [("size", C.c_size_t), ("gpu", C.c_int32)]


class Model(C.Structure):
    _fields_ = [("size", C.c_size_t), ("path", C.c_char_p), ("name", C.c_char_p)]


class Salm(C.Structure):
    _fields_ = [("size", C.c_size_t), ("encoder_path", C.c_char_p)] + [
        (key, C.c_int32) for key in ("max_sequences", "mtp_draft", "n_cpu_moe", "batched",
                                    "n_ctx_per_sequence", "max_context", "n_batch", "encoder_max_batch")
    ] + [("require_gpu_compute", C.c_bool)]


class Recognizer(C.Structure):
    _fields_ = [("size", C.c_size_t)] + [(key, C.c_void_p) for key in (
        "backend", "model", "streaming", "decoder", "vad", "endpointing", "postproc", "diar", "batching", "salm")]


class SalmSegment(C.Structure):
    _fields_ = [("size", C.c_size_t), ("start", C.c_double), ("end", C.c_double), ("speaker_slot", C.c_int32)]


def bind(path):
    lib = C.CDLL(str(path))
    declarations = {
        "nemo_speech_asr_sdk_abi_version": ([], C.c_uint32),
        "nemo_speech_asr_last_error": ([], C.c_char_p),
        "nemo_speech_asr_create": ([C.POINTER(Recognizer), C.POINTER(C.c_void_p)], C.c_int),
        "nemo_speech_asr_destroy": ([C.c_void_p], None),
        "nemo_speech_asr_diarize_f32": ([C.c_void_p, C.c_void_p, C.POINTER(C.c_float), C.c_size_t,
                                         C.c_int32, C.POINTER(C.c_void_p)], C.c_int),
        "nemo_speech_asr_result_destroy": ([C.c_void_p], None),
        "nemo_speech_asr_result_salm_activity_frames": ([C.c_void_p], C.c_int64),
        "nemo_speech_asr_result_salm_activity_speakers": ([C.c_void_p], C.c_int32),
        "nemo_speech_asr_result_salm_activity_frame_seconds": ([C.c_void_p], C.c_double),
        "nemo_speech_asr_result_salm_activity_probs": ([C.c_void_p, C.POINTER(C.c_float), C.c_size_t], C.c_int),
        "nemo_speech_asr_result_salm_segment_count": ([C.c_void_p], C.c_size_t),
        "nemo_speech_asr_result_salm_segment_at": ([C.c_void_p, C.c_size_t, C.POINTER(SalmSegment)], C.c_bool),
        "nemo_speech_diar_postprocess_f32": ([C.POINTER(C.c_float), C.c_size_t, C.c_int64, C.c_int32,
                                               C.c_double, C.c_void_p, C.POINTER(Segment), C.c_size_t,
                                               C.POINTER(C.c_size_t)], C.c_int),
    }
    for component in ("encoder", "decoder"):
        for field in ("backend", "device"):
            declarations[f"nemo_speech_asr_result_salm_{component}_{field}"] = ([C.c_void_p], C.c_char_p)
        declarations[f"nemo_speech_asr_result_salm_{component}_gpu_verified"] = ([C.c_void_p], C.c_bool)
    for name, (arguments, result) in declarations.items():
        function = getattr(lib, name)
        function.argtypes, function.restype = arguments, result
    if lib.nemo_speech_asr_sdk_abi_version() != 3:
        raise RuntimeError("requires matching patched SDK ABI3")
    return lib


def run(args):
    args.output_dir.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    source_identity = None
    decoder_sha = None
    source_revision = "6a0b4021f8a4d09d2cbc48ef27193564b0c21510"
    if args.source_receipt or args.archive_receipt:
        if not args.source_receipt or not args.archive_receipt:
            raise ValueError("source and archive receipts must be supplied together")
        source = json.loads(args.source_receipt.read_text())
        archive = json.loads(args.archive_receipt.read_text())
        if (source["status"] != "complete"
                or archive["source_receipt_sha256"] != sha256(args.source_receipt)
                or archive["sha256"] != source["output_sha256"]
                or archive["bytes"] != args.model.stat().st_size
                or archive["name"] != args.model.name
                or archive["checkpoint_id"] != source["checkpoint_id"]
                or args.model.stat().st_mode & 0o222):
            raise ValueError("decoder does not match its sealed source/archive receipts")
        decoder_sha = source["output_sha256"]
        source_revision = source["source"]["revision"]
        source_identity = dict(source=source["source"], checkpoint_id=source["checkpoint_id"],
            source_receipt_sha256=sha256(args.source_receipt),
            archive_receipt_sha256=sha256(args.archive_receipt),
            hash_verification_scope=archive["verification_scope"])
    encoder_sha = sha256(args.encoder)
    if args.encoder_receipt:
        encoder_source = json.loads(args.encoder_receipt.read_text())
        if encoder_source["candidate_sha256"] != encoder_sha:
            raise ValueError("encoder differs from native conversion comparison receipt")
        if source_identity and encoder_source["source_checkpoint_id"] != source_identity["checkpoint_id"]:
            raise ValueError("encoder and decoder source receipts name different native checkpoints")
    runtime = dict(argv=sys.argv, adapter_sha256=sha256(__file__), python=sys.executable,
                   library=str(args.library.resolve()), library_sha256=sha256(args.library),
                   decoder_path=str(args.model.resolve()), decoder_sha256=decoder_sha or sha256(args.model),
                   encoder_path=str(args.encoder.resolve()), encoder_sha256=encoder_sha,
                   checkpoint_revision=source_revision,
                   sdk_source="abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8",
                   task="native encoder-only diarization; no decoder generation", require_gpu_compute=True)
    if source_identity:
        runtime["source_identity"] = source_identity
    if args.encoder_receipt:
        runtime["encoder_conversion_receipt_sha256"] = sha256(args.encoder_receipt)
    runtime["encoder_precision"] = args.encoder_precision
    result = dict(schema_version=1, fixture_id=args.fixture_id,
                  model=f"NVIDIA-Nemotron-3.5-Transcribe:encoder-only:{args.encoder_precision}", status="failed",
                  timing_kind="native", produces_text=False, audio_duration=0, covered_until=0,
                  segments=[], runtime=runtime)
    lib, recognizer, native = None, C.c_void_p(), C.c_void_p()
    try:
        if sys.byteorder != "little":
            raise RuntimeError("posterior receipt requires little endian")
        with wave.open(str(args.audio), "rb") as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (16000, 1, 2):
                raise ValueError("requires canonical mono16k PCM16 fixture")
            pcm = array("h", source.readframes(source.getnframes()))
        audio = array("f", (value / 32768.0 for value in pcm))
        duration = len(audio) / 16000
        result["audio_duration"] = duration
        runtime["audio_sha256"] = sha256(args.audio)
        lib = bind(args.library)

        def check(status):
            if status:
                message = lib.nemo_speech_asr_last_error()
                raise RuntimeError(f"SDK status{status}: {message.decode() if message else ''}")

        backend = Backend(size=C.sizeof(Backend), gpu=0)
        model = Model(size=C.sizeof(Model), path=str(args.model.resolve()).encode())
        salm = Salm(size=C.sizeof(Salm), encoder_path=str(args.encoder.resolve()).encode(),
                    max_sequences=1, mtp_draft=0, n_cpu_moe=0, batched=0,
                    n_ctx_per_sequence=73728, max_context=73728, n_batch=1024, encoder_max_batch=4,
                    require_gpu_compute=True)
        config = Recognizer(size=C.sizeof(Recognizer), backend=C.addressof(backend),
                            model=C.addressof(model), salm=C.addressof(salm))
        load = time.monotonic()
        check(lib.nemo_speech_asr_create(C.byref(config), C.byref(recognizer)))
        runtime["load_seconds"] = time.monotonic() - load
        compute = time.monotonic()
        view = (C.c_float * len(audio)).from_buffer(audio)
        check(lib.nemo_speech_asr_diarize_f32(recognizer, None, view, len(audio), 16000, C.byref(native)))
        runtime["inference_wall_seconds"] = time.monotonic() - compute
        proof = {}
        for component in ("encoder", "decoder"):
            entry = {}
            for field in ("backend", "device"):
                value = getattr(lib, f"nemo_speech_asr_result_salm_{component}_{field}")(native)
                entry[field] = value.decode() if value else ""
            entry["execution_verified"] = bool(getattr(lib, f"nemo_speech_asr_result_salm_{component}_gpu_verified")(native))
            proof[component] = entry
        runtime["inference_provenance"] = proof
        if not proof["encoder"]["execution_verified"] or proof["decoder"]["execution_verified"]:
            raise RuntimeError("encoder-only proof absent or incorrectly inherited decoder proof")
        frames = lib.nemo_speech_asr_result_salm_activity_frames(native)
        speakers = lib.nemo_speech_asr_result_salm_activity_speakers(native)
        period = lib.nemo_speech_asr_result_salm_activity_frame_seconds(native)
        if frames <= 0 or speakers != 8 or not math.isfinite(period) or abs(frames * period - duration) > 0.02:
            raise RuntimeError("genuine posterior coverage differs from fixture")
        probabilities = (C.c_float * (frames * speakers))()
        check(lib.nemo_speech_asr_result_salm_activity_probs(native, probabilities, len(probabilities)))
        if not all(math.isfinite(value) and 0 <= value <= 1 for value in probabilities):
            raise RuntimeError("invalid activity probabilities")
        binary = args.output_dir / "posteriors.f32"
        with binary.open("xb") as out:
            out.write(bytes(probabilities))
        binary.chmod(0o444)
        result["posterior"] = dict(file=binary.name, sha256=sha256(binary), dtype="float32-le",
                                   frames=frames, speakers=speakers, frame_seconds=period, base_frame=0)

        def append(rows, start, end, slot):
            start, end = max(0, start), min(duration, end)
            if not all(math.isfinite(value) for value in (start, end)) or not 0 <= slot < speakers:
                raise RuntimeError("invalid native activity segment")
            if start < end:
                rows.append(dict(start=start, end=end, speaker=f"slot:{slot}"))

        for index in range(lib.nemo_speech_asr_result_salm_segment_count(native)):
            segment = SalmSegment(size=C.sizeof(SalmSegment))
            if not lib.nemo_speech_asr_result_salm_segment_at(native, index, C.byref(segment)):
                raise RuntimeError("native SALM segment retrieval failed")
            append(result["segments"], segment.start, segment.end, segment.speaker_slot)
        result.update(status="complete", covered_until=duration)
        runtime["postprocessing"] = "original integrated3.5 activity threshold; unchanged"
        count = C.c_size_t()
        check(lib.nemo_speech_diar_postprocess_f32(probabilities, len(probabilities), frames, speakers,
                                                  period, None, None, 0, C.byref(count)))
        rows = (Segment * count.value)()
        check(lib.nemo_speech_diar_postprocess_f32(probabilities, len(probabilities), frames, speakers,
                                                  period, None, rows, count.value, C.byref(count)))
        processed = []
        for segment in rows:
            append(processed, segment.start_time, segment.end_time, segment.speaker - 1)
        post = {**result, "segments": processed, "runtime": {**runtime,
                "postprocessing": "same native CallHome as dedicated3; frozen before scoring",
                "postprocessing_parameters": dict(onset=0.641, offset=0.561, pad_onset=0.229,
                                                   pad_offset=0.079, min_duration_on=0.511, min_duration_off=0.296)}}
        write_json(args.output_dir / "result-callhome.json", post)
    except Exception as error:
        result["status"] = "failed"
        result["error"] = dict(type=type(error).__name__, message=str(error), traceback=traceback.format_exc())
    finally:
        if lib and native:
            lib.nemo_speech_asr_result_destroy(native)
        if lib and recognizer:
            lib.nemo_speech_asr_destroy(recognizer)
        runtime.update(process_wall_seconds=time.monotonic() - started,
                       peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        write_json(args.output_dir / "result.json", result)
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--fixture-id", required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--encoder-precision", choices=("F16", "F32-mode"), default="F16")
    parser.add_argument("--source-receipt", type=Path)
    parser.add_argument("--archive-receipt", type=Path)
    parser.add_argument("--encoder-receipt", type=Path)
    raise SystemExit(run(parser.parse_args()))
