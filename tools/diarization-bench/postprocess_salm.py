#!/usr/bin/env python3
"""Apply a native encoder-only diagnostic receipt to identical ASR evidence.

Benchmark derivation only: require original activity/slot identity to match
exactly, retain every original word and raw decoder text, change activity only.
No gold, speaker remapping, text generation or neural inference occurs here.
"""
import argparse
import copy
import json
from pathlib import Path
import sys
from diarizer_native import sha256, write_json


def activity(rows):
    return [{key: row[key] for key in ("start", "end", "speaker")} for row in rows]


def compose(asr, native, processed):
    if any(row["status"] != "complete" for row in (asr, native, processed)):
        raise ValueError("requires complete ASR and encoder diagnostic receipts")
    if len({row["fixture_id"] for row in (asr, native, processed)}) != 1:
        raise ValueError("fixture IDs differ")
    if len({row["audio_duration"] for row in (asr, native, processed)}) != 1:
        raise ValueError("audio durations differ")
    hashes = [row.get("runtime", {}).get("audio_sha256") for row in (asr, native, processed)]
    if not all(hashes) or len(set(hashes)) != 1:
        raise ValueError("source audio hash missing or different")
    if activity(asr["segments"]) != activity(native["segments"]):
        raise ValueError("encoder-only original activity/slot identities do not exactly match ASR")
    if native["posterior"] != processed["posterior"]:
        raise ValueError("postprocessing used different posterior evidence")
    result = copy.deepcopy(asr)
    result["model"] = "NVIDIA3.5Transcribe:same-native-CallHome-activity"
    result["source_asr_segments"] = copy.deepcopy(asr["segments"])
    result["segments"] = copy.deepcopy(processed["segments"])
    result["runtime"] = dict(audio_sha256=hashes[0],
                              source_asr_runtime=asr["runtime"],
                              encoder_diagnostic_runtime=native["runtime"],
                              postprocessing_runtime=processed["runtime"],
                              exact_original_activity_and_slots_match=True,
                              original_words_and_timestamps_unchanged=True,
                              reference_annotations_used=False)
    result["limitations"] = ["Activity-only native postprocessor comparison, not a new decoding run.",
                             "Parameters were frozen from the pinned dedicated3 CallHome defaults before scoring."]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asr-result", type=Path, required=True)
    parser.add_argument("--asr-raw", type=Path, required=True)
    parser.add_argument("--native-result", type=Path, required=True)
    parser.add_argument("--processed-result", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compose(*(json.loads(path.read_text()) for path in
                       (args.asr_result, args.native_result, args.processed_result)))
    raw = json.loads(args.asr_raw.read_text())
    text = raw.get("raw_model_text", raw.get("speechlm", {}).get("text"))
    if result.get("words") and (not isinstance(text, str) or not text.strip()):
        raise ValueError("genuine source decoder text missing")
    result["raw_model_text"] = text
    result["text"] = raw.get("text", result.get("text", ""))
    result["runtime"].update(adapter_sha256=sha256(__file__), argv=sys.argv,
                              source_asr_sha256=sha256(args.asr_result),
                              source_asr_raw_sha256=sha256(args.asr_raw),
                              source_native_sha256=sha256(args.native_result),
                              source_processed_sha256=sha256(args.processed_result))
    write_json(args.output, result)
