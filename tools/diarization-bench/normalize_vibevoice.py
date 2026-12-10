#!/usr/bin/env python3
"""Normalize retained VibeVoice rich output without rerunning inference.

Every original record stays in native_records; only the finite explicit event
policy separates nonlexical descriptions from the words-only scoring view.
Completion requires native EOS, a complete strict JSON array and valid records.
"""
import argparse
import hashlib
import json
from pathlib import Path

from vibevoice_offline import native_segments


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    value = json.loads(args.capture.read_text())
    events = [json.loads(line) for line in args.raw.read_text().splitlines()]
    generated = [event for event in events if event.get("event") == "generated"]
    if len(generated) != 1 or not isinstance(generated[0].get("native_parsed_output"), list):
        raise ValueError("capture must contain exactly one native parsed generation")
    records = generated[0]["native_parsed_output"]
    segments, non_speech, invalid = native_segments(records, value["audio_duration"])
    complete = (value.get("status") != "failed" and "error" not in value
                and value["runtime"].get("terminated_with_eos") is True
                and value["runtime"].get("strict_json_complete") is True and not invalid)
    original_status = value["status"]
    value.update(segments=segments, non_speech_events=non_speech, native_records=records,
                 status="complete" if complete else "partial",
                 covered_until=value["audio_duration"] if complete else value["covered_until"])
    value["runtime"].update(normalization_version=4, original_capture_status=original_status,
                            invalid_segments=invalid,
                            normalization_receipts={"capture_sha256": sha256(args.capture),
                                "raw_sha256": sha256(args.raw), "normalizer_sha256": sha256(Path(__file__)),
                                "event_adapter_sha256": sha256(Path(__file__).with_name("vibevoice_offline.py"))})
    with args.output.open("x") as output:
        json.dump(value, output, indent=2, allow_nan=False)
        output.write("\n")
    args.output.chmod(0o444)
    print(args.output)


if __name__ == "__main__":
    main()
