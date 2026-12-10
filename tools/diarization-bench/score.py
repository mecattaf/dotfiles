#!/usr/bin/env python3
"""Score one complete fixture with pyannote.metrics and MeetEval; never relabel chunks."""
import argparse
import dataclasses
from importlib.metadata import version
import json
import math
from pathlib import Path
from prepare import json_bytes, normalize_text, sha256


def validate_rows(rows, duration, *, allow_point=False):
    for row in rows:
        start, end = row["start"], row["end"]
        if not all(isinstance(t, (int, float)) and math.isfinite(t) for t in (start, end)):
            raise ValueError("non-finite or non-numeric segment boundary")
        if not (0 <= start <= end <= duration + 1e-6) or (start == end and not allow_point):
            raise ValueError(f"segment outside fixture or empty: {row}")
        if not isinstance(row["speaker"], str) or not row["speaker"].strip():
            raise ValueError("speaker must be a non-empty string")


def annotation(rows, fixture_id):
    from pyannote.core import Annotation, Segment
    result = Annotation(uri=fixture_id)
    for index, row in enumerate(rows):
        # Track index preserves simultaneous distinct speakers, even on equal bounds.
        result[Segment(row["start"], row["end"]), index] = row["speaker"]
    # Union duplicate/overlapping intervals of each speaker before metrics.
    return result.support()


def transcription(rows, fixture_id):
    from meeteval.io import SegLST
    return SegLST([{"session_id": fixture_id, "speaker": row["speaker"],
                    "start_time": row["start"], "end_time": row["end"],
                    "words": normalize_text(row.get("text", ""))}
                   for row in rows if normalize_text(row.get("text", ""))])


def score(reference, hypothesis):
    from pyannote.core import Segment, Timeline
    from pyannote.metrics.diarization import DiarizationErrorRate, JaccardErrorRate
    from meeteval.wer.wer.cp import cp_word_error_rate
    from meeteval.wer.wer.time_constrained import time_constrained_minimum_permutation_word_error_rate

    if reference["fixture_id"] != hypothesis["fixture_id"]:
        raise ValueError("reference and hypothesis fixture IDs differ")
    duration = reference["audio_duration"]
    observed_sha = hypothesis.get("runtime", {}).get("audio_sha256")
    if observed_sha and reference.get("audio_sha256") != observed_sha:
        raise ValueError("hypothesis used different audio bytes")
    if hypothesis["status"] not in ("complete", "partial", "failed"):
        raise ValueError("unknown completion status")
    if hypothesis["timing_kind"] not in ("native", "chunk_bounds", "forced_alignment"):
        raise ValueError("unknown timestamp provenance")
    if hypothesis["status"] != "failed" and abs(hypothesis["audio_duration"] - duration) > 1e-6:
        raise ValueError("reference and hypothesis audio durations differ")
    covered = hypothesis["covered_until"]
    if not isinstance(covered, (int, float)) or not math.isfinite(covered) or not 0 <= covered <= duration + 1e-6:
        raise ValueError("covered_until outside fixture")
    if hypothesis["status"] == "complete" and abs(covered - duration) > 1e-6:
        raise ValueError("complete output must account for the full input including silence")
    validate_rows(reference["segments"], duration)
    validate_rows(hypothesis["segments"], duration)
    # Streaming can split a literal word between chunk text fragments. Keep
    # the original activity rows for DER, but allow a separately evidenced
    # concatenated text view for cpWER. Its bounds stay coarse, never words.
    lexical_rows = hypothesis.get("transcription_segments")
    if lexical_rows is not None:
        if not isinstance(lexical_rows, list):
            raise ValueError("transcription_segments must be a list")
        if any(not isinstance(row, dict) or not all(key in row for key in ("start", "end", "speaker", "text"))
               or isinstance(row["start"], bool) or isinstance(row["end"], bool) for row in lexical_rows):
            raise ValueError("malformed transcription_segments row")
        validate_rows(lexical_rows, duration)
        if any(not isinstance(row.get("text"), str) for row in lexical_rows):
            raise ValueError("transcription_segments requires literal text")
        if hypothesis.get("transcription_timing_kind") != "chunk_bounds":
            raise ValueError("transcription_segments requires chunk_bounds provenance")
    # CTC can emit a word at a single instant. Keep the native point rather
    # than inventing a duration; speech-activity intervals still must be nonempty.
    validate_rows(reference.get("words", []), duration, allow_point=True)
    validate_rows(hypothesis.get("words", []), duration, allow_point=True)
    fixture_id = reference["fixture_id"]
    ref = annotation(reference["segments"], fixture_id)
    hyp = annotation(hypothesis["segments"], fixture_id)
    uem = Timeline([Segment(0, duration)], uri=fixture_id)
    protocols = []
    for half_width in (0.0, 0.25):
        # Pinned pyannote 4.3.0 extrudes t +/- collar/2. Explicitly report both.
        der = DiarizationErrorRate(collar=2 * half_width, skip_overlap=False)
        jer = JaccardErrorRate(collar=2 * half_width, skip_overlap=False)
        detail = der(ref, hyp, uem=uem, detailed=True)
        protocols.append({"collar_half_width_seconds": half_width,
                          "pyannote_collar_seconds": 2 * half_width,
                          "overlap_included": True,
                          "der": {str(k): float(v) for k, v in detail.items()},
                          "jer": float(jer(ref, hyp, uem=uem)),
                          "mapping": der.optimal_mapping(ref, hyp, uem=uem)})
    result = {
        "schema_version": 1, "fixture_id": fixture_id,
        "model": hypothesis.get("model"), "status": hypothesis["status"],
        "timing_kind": hypothesis["timing_kind"],
        "audio_duration_seconds": duration, "covered_until_seconds": covered,
        "input_coverage_fraction": min(covered / duration, 1.0),
        "complete": hypothesis["status"] == "complete", "protocols": protocols,
        "reference_speaker_count": len(ref.labels()),
        "hypothesis_speaker_count": len(hyp.labels()),
        "speaker_count_absolute_error": abs(len(ref.labels()) - len(hyp.labels())),
        "permutation_scope": "one mapping per entire fixture; no chunk reassignment",
        "reference_protocol": reference.get("reference_protocol"),
        "input_sha256_verified": bool(observed_sha),
        "metric_versions": {name: version(name) for name in
                            ("pyannote.metrics", "pyannote.core", "meeteval", "numpy", "scipy")},
        "word_metrics": None,
        "point_word_timestamps": sum(row["start"] == row["end"] for row in hypothesis.get("words", [])),
    }
    text_rows = hypothesis.get("words") or (lexical_rows if lexical_rows is not None else hypothesis["segments"])
    has_text = any(normalize_text(row.get("text", "")) for row in text_rows)
    # A partial/failed textual run with zero words has deletions, not a free pass.
    produces_text = hypothesis.get("produces_text", has_text)
    if reference.get("words") and produces_text:
        reference_words = transcription(reference["words"], fixture_id)
        hypothesis_text = transcription(text_rows, fixture_id)
        cpwer = cp_word_error_rate(reference_words, hypothesis_text)
        result["word_metrics"] = {"cpwer": dataclasses.asdict(cpwer), "tcpwer": None,
                                  "text_normalization": reference["text_normalization"]}
        if lexical_rows is not None and not hypothesis.get("words"):
            result["word_metrics"]["transcription_source"] = "transcription_segments"
        word_timing_kind = hypothesis.get("word_timing_kind", hypothesis["timing_kind"])
        if hypothesis.get("words") and word_timing_kind in ("native", "forced_alignment"):
            tcpwer = time_constrained_minimum_permutation_word_error_rate(
                reference_words, hypothesis_text, collar=5.0)
            result["word_metrics"]["tcpwer"] = dataclasses.asdict(tcpwer)
            result["word_metrics"]["tcpwer_collar_seconds"] = 5.0
            result["word_metrics"]["word_timing_kind"] = word_timing_kind
        else:
            result["word_metrics"]["tcpwer_unscored_reason"] = "no native or forced-aligned word timestamps"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--hypothesis", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = score(json.loads(args.reference.read_text()), json.loads(args.hypothesis.read_text()))
    result["receipts"] = {"reference_sha256": sha256(args.reference),
                          "hypothesis_sha256": sha256(args.hypothesis),
                          "scorer_sha256": sha256(__file__)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Receipt creation is exclusive: reruns need a new output name.
    with args.output.open("xb") as f:
        f.write(json_bytes(result))
    args.output.chmod(0o444)
    print(args.output)


if __name__ == "__main__":
    main()
