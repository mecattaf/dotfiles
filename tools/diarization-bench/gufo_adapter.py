#!/usr/bin/env python3
"""One native Gufo transcription with immutable output and scoring evidence."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import resource
import subprocess
import time
import wave


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", required=True, type=Path)
    parser.add_argument("--fixture-id", required=True)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--context", type=int, default=73728)
    args = parser.parse_args()
    with wave.open(str(args.audio), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    budget = min(65536, max(24, math.ceil(6 * duration - 1e-9) + 24))
    argv = [str(args.binary), "transcribe", "--model", str(args.model),
            "--language", "en", "--context", str(args.context),
            "--max-tokens", str(budget), "--format", "json", str(args.audio)]
    args.output_dir.mkdir(parents=True, exist_ok=False)
    runtime = {"argv": argv, "binary_sha256": sha256(args.binary),
               "audio_sha256": sha256(args.audio), "context": args.context,
               "max_new_tokens": budget, "wall_seconds": None,
               "measurement_scope": "one cold Gufo CLI process including model load"}
    (args.output_dir / "request.json").write_text(json.dumps(runtime, indent=2) + "\n")
    native = args.output_dir / "native.json"
    started = time.monotonic()
    with native.open("xb") as out, (args.output_dir / "stderr.log").open("xb") as err:
        completed = subprocess.run(argv, stdout=out, stderr=err, check=False)
    runtime.update(wall_seconds=time.monotonic() - started, exit_code=completed.returncode,
                   peak_host_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                   native_sha256=sha256(native))
    result = {"schema_version": 1, "fixture_id": args.fixture_id,
              "model": "gufo:nemotron-3.5-transcribe:IQ4_NL/F16",
              "timing_kind": "native", "word_timing_kind": "forced_alignment",
              "status": "failed", "audio_duration": duration, "covered_until": 0,
              "segments": [], "words": [], "produces_text": True, "runtime": runtime}
    if completed.returncode == 0:
        try:
            raw = json.loads(native.read_text())
            native_duration = raw["audio_samples"] / raw["sample_rate"]
            if abs(native_duration - duration) > 1e-6:
                raise ValueError("native duration differs from input")
            result.update(status="partial" if raw.get("incomplete") else "complete",
                          covered_until=duration,
                          timing_kind=raw.get("segment_timestamp_source", "native"),
                          word_timing_kind=raw.get("word_timestamp_source", "forced_alignment"),
                          segments=[{**row, "speaker": row.get("speaker", "unknown")}
                                    for row in raw.get("segments", [])],
                          words=[{"start": row["start"], "end": row["end"],
                                  "speaker": row.get("speaker", "unknown"), "text": row["word"]}
                                 for row in raw.get("words", [])])
            runtime.update(native_text=raw["text"], native_timings=raw.get("timings"),
                           inference_provenance=raw.get("inference_provenance"),
                           alignment_status=raw.get("alignment_status"),
                           unaligned_words=raw.get("unaligned_words"),
                           native_generated_tokens=raw.get("generated_tokens"),
                           backend=raw.get("backend"))
        except (ValueError, KeyError, TypeError) as error:
            runtime["normalization_error"] = str(error)
    with (args.output_dir / "result.json").open("x") as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write("\n")
    print(args.output_dir / "result.json")
    raise SystemExit(completed.returncode or (1 if result["status"] == "failed" else 0))


if __name__ == "__main__":
    main()
