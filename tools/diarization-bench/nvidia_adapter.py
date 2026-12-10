#!/usr/bin/env python3
"""Run pinned NeMo-Speech.cpp once; preserve raw words and normalize for scoring.

GPU serialization belongs to the caller. Run on compute through runtime-test.
Native speaker activity and CTC-aligned overlap words remain separate.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import resource
import subprocess
import time
import wave

SOURCE_SHA = "abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8"
MODEL = "nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B:IQ4_NL/F16"


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def normalize(raw, fixture_id, duration, metadata):
    details = raw.get("speechlm")
    if details is None or "diarization" not in details:
        raise ValueError("Missing native speaker activity; apply nvidia_cli_details.patch before benchmarking")
    segments = []
    for s in details["diarization"]:
        start, end = float(s["start"]), float(s["end"])
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < duration
                and start < end <= duration + 0.1):
            raise ValueError(f"Invalid native speaker interval: {s!r}")
        segments.append({"start": start, "end": min(end, duration),
                         "speaker": f"slot:{s['speaker_slot']}"})
    words = []
    missing_speakers = 0
    overlap_words = [w for stream in details.get("speaker_words", {}).values() for w in stream]
    for w in overlap_words:
        start, end = float(w["start"]), float(w["end"])
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start <= duration
                and start <= end <= duration + 0.1):
            raise ValueError(f"Invalid native word interval: {w!r}")
        speaker = f"slot:{w['speaker_slot']}" if w.get("speaker_slot", -1) >= 0 else "unknown"
        missing_speakers += speaker == "unknown"
        words.append({"start": start, "end": min(end, duration), "speaker": speaker,
                      "text": w["text"], "inline_speaker": w.get("inline_speaker")})
    words.sort(key=lambda w: (w["start"], w["end"], w["speaker"]))
    metadata["missing_speaker_word_count"] = missing_speakers
    metadata["native_text"] = raw.get("text", "")
    metadata["alignment_status"] = details.get("alignment_status")
    metadata["unaligned_words"] = details.get("unaligned_words")
    metadata["alignment_failure_reason"] = details.get("alignment_failure_reason")
    metadata["word_timing_kind"] = "forced_alignment"
    metadata["speaker_activity_kind"] = "native_parallel_speaker_encoder"
    metadata["diarization_frame_seconds"] = details.get("diarization_frame_seconds")
    partial = (missing_speakers or details.get("unaligned_words", 0)
               or (raw.get("text") and details.get("alignment_status") != "aligned"))
    return {"schema_version": 1, "fixture_id": fixture_id, "model": MODEL,
            "timing_kind": "native", "status": "partial" if partial else "complete",
            "audio_duration": duration, "covered_until": duration,
            "segments": segments, "words": words, "produces_text": True,
            "word_timing_kind": "forced_alignment", "runtime": metadata}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audio", type=Path, required=True)
    p.add_argument("--fixture-id", required=True)
    p.add_argument("--output-dir", type=Path, required=True, help="New immutable run directory")
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--encoder", type=Path)
    p.add_argument("--threads", type=int, default=8)
    p.add_argument("--prepare-only", action="store_true")
    a = p.parse_args()
    with wave.open(str(a.audio), "rb") as f:
        duration = f.getnframes() / f.getframerate()
        audio_format = {"rate": f.getframerate(), "channels": f.getnchannels(), "sample_width": f.getsampwidth()}
    # Native SalmRecognitionBackend already derives each request's output budget.
    budget = max(24, math.ceil(duration * 6 - 1e-9) + 24)
    a.output_dir.mkdir(parents=True, exist_ok=False)
    raw_path = a.output_dir / "native.json"
    argv = [str(a.binary), "transcribe", str(a.audio.resolve()), "--model", str(a.model.resolve()),
            "--device", "vulkan", "--format", "json", "--diarize", "--word-times", "-l", "en",
            "--output", str(raw_path.resolve()), "--no-warmup",
            "--asr.backend.threads", str(a.threads), "--asr.salm.batched=false",
            "--asr.salm.mtp_draft", "0", "--asr.salm.max_sequences", "1",
            "--asr.salm.n_ctx_per_sequence", "32768", "--asr.salm.max_context", "32768",
            "--asr.salm.n_batch", "1024", "--asr.salm.encoder_max_batch", "4",
            "--asr.salm.encoder_ahead_seconds", "3600"]
    if a.encoder:
        argv += ["--salm-encoder", str(a.encoder.resolve())]
    metadata = {"engine": "NVIDIA/NeMo-Speech.cpp", "source_sha": SOURCE_SHA,
                "decoder_precision": "IQ4_NL", "encoder_precision": "F16",
                "backend": "Vulkan", "speculation": "disabled: unsupported by upstream Vulkan path",
                "temperature": 0, "argv": argv, "audio_sha256": sha256(a.audio), "audio_format": audio_format,
                "native_duration_derived_output_budget": budget, "wall_seconds": None, "load_seconds": None,
                "encode_seconds": None, "decode_seconds": None, "first_event_seconds": None,
                "peak_gpu_memory_bytes": None, "native_receipt": str(raw_path),
                "measurement_scope": "one cold CLI invocation including load; component times unavailable"}
    selection = Path(__file__).with_name("nvidia_selection.json")
    if selection.is_file():
        metadata["selection_manifest"] = json.loads(selection.read_text())
        metadata["selection_manifest_sha256"] = sha256(selection)
    metadata["binary_sha256"] = sha256(a.binary) if a.binary.is_file() else None
    (a.output_dir / "request.json").write_text(json.dumps(metadata, indent=2) + "\n")
    if a.prepare_only:
        print(json.dumps({"prepared": True, "argv": argv}))
        return
    started = time.monotonic()
    with (a.output_dir / "stdout.log").open("xb") as out, (a.output_dir / "stderr.log").open("xb") as err:
        result = subprocess.run(argv, stdout=out, stderr=err, check=False)
    metadata["wall_seconds"] = time.monotonic() - started
    metadata["peak_host_rss_kib"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    metadata["exit_code"] = result.returncode
    if result.returncode or not raw_path.exists():
        normalized = {"schema_version": 1, "fixture_id": a.fixture_id, "model": MODEL,
                      "timing_kind": "native", "status": "failed", "audio_duration": duration,
                      "covered_until": 0, "segments": [], "produces_text": True,
                      "word_timing_kind": "forced_alignment", "runtime": metadata}
    else:
        metadata["native_sha256"] = sha256(raw_path)
        try:
            normalized = normalize(json.loads(raw_path.read_text()), a.fixture_id, duration, metadata)
        except (ValueError, KeyError, TypeError) as error:
            metadata["normalization_error"] = str(error)
            normalized = {"schema_version": 1, "fixture_id": a.fixture_id, "model": MODEL,
                          "timing_kind": "native", "status": "failed", "audio_duration": duration,
                          "covered_until": 0, "segments": [], "produces_text": True,
                          "word_timing_kind": "forced_alignment", "runtime": metadata}
    with (a.output_dir / "result.json").open("x") as f:
        json.dump(normalized, f, indent=2)
        f.write("\n")
    print(a.output_dir / "result.json")
    if normalized["status"] == "failed":
        raise SystemExit(result.returncode or 1)


if __name__ == "__main__":
    main()
