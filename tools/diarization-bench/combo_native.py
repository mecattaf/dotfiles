#!/usr/bin/env python3
"""Isolated3.5Transcribe+3Diar word attribution experiments.

This composes existing complete receipts; it is not the official masked-ASR
0.6B pipeline. No labels or scores from reference annotations are read.
"""
import argparse
from array import array
import copy
import json
import itertools
import math
from pathlib import Path
import sys
from diarizer_native import sha256, write_json


def assign_word(start, end, posterior, speakers, frame_seconds, base_frame=0):
    """NeMo-Speech.cpp diar_pipeline.cpp307–338, V3 integer160ms anchor16frames.

    Evidence outside retained history remains unknown, rather than inventing
    a mapping after compaction. Complete fixtures here retain the whole file.
    """
    frames = len(posterior) // speakers
    if frames == 0 or start < base_frame * frame_seconds:
        return None, [], False
    f0 = int(start / frame_seconds)
    f1 = min(math.ceil(end / frame_seconds), f0 + 16)
    f0 = min(max(f0, base_frame), base_frame + frames - 1)
    f1 = max(f0 + 1, min(f1, base_frame + frames))
    means = [sum(posterior[(frame - base_frame) * speakers + speaker] for frame in range(f0, f1))
             / (f1 - f0) for speaker in range(speakers)]
    if not all(math.isfinite(value) and 0 <= value <= 1 for value in means):
        return None, means, False
    best = 0
    for speaker in range(1, speakers):
        if means[speaker] > means[best]:
            best = speaker
    return best, means, f0 == base_frame + frames - 1 and start >= (base_frame + frames) * frame_seconds


def global_coactivity_mapping(asr, posterior, info):
    """One injective mapping from source activity to independent posteriors.

    The objective is posterior-weighted overlap seconds, without references,
    word text or timing changes. Exact ambiguous optima remain unknown.
    """
    labels = sorted({word.get("speaker") for word in asr["words"]
                     if isinstance(word.get("speaker"), str) and word["speaker"] != "unknown"})
    speakers, period, base = info["speakers"], info["frame_seconds"], info["base_frame"]
    if len(labels) > speakers or base != 0:
        raise ValueError("global mapping requires enough target slots and complete retained history")
    if not labels:
        return {}, dict(source_labels=[], selected_slots=[], objective_seconds=0,
                        runner_up_objective_seconds=0, objective_gap_seconds=0,
                        ambiguous_source_labels=[], weak_source_labels_below05=[],
                        selected_mean_probabilities={}, reference_annotations_used=False)
    weights, durations = [], []
    for label in labels:
        intervals = sorted((row["start"], row["end"]) for row in asr["segments"] if row["speaker"] == label)
        union = []
        for start, end in intervals:
            if union and start <= union[-1][1]:
                union[-1][1] = max(union[-1][1], end)
            else:
                union.append([start, end])
        values, duration = [0.0] * speakers, 0.0
        for start, end in union:
            for frame in range(max(0, int(start / period)), min(info["frames"], math.ceil(end / period))):
                overlap = max(0.0, min(end, (frame + 1) * period) - max(start, frame * period))
                duration += overlap
                for speaker in range(speakers):
                    values[speaker] += overlap * posterior[frame * speakers + speaker]
        weights.append(values)
        durations.append(duration)
    best, second, winners = -math.inf, -math.inf, []
    best_assignment = None
    for assignment in itertools.permutations(range(speakers), len(labels)):
        value = sum(weights[row][speaker] for row, speaker in enumerate(assignment))
        tolerance = 1e-10 * max(1.0, abs(value), abs(best) if math.isfinite(best) else 0)
        if value > best + tolerance:
            second, best = best, value
            winners = [{speaker} for speaker in assignment]
            best_assignment = assignment
        else:
            second = max(second, value)
            if abs(value - best) <= tolerance:
                for choices, speaker in zip(winners, assignment):
                    choices.add(speaker)
    mapping = {label: (next(iter(winners[row])) if durations[row] > 0 and len(winners[row]) == 1 else None)
               for row, label in enumerate(labels)}
    evidence = dict(source_labels=labels, posterior_overlap_seconds=weights,
                    source_activity_seconds=durations, selected_slots=best_assignment,
                    objective_seconds=best, runner_up_objective_seconds=second,
                    objective_gap_seconds=best - second, reference_annotations_used=False,
                    selected_mean_probabilities={label: (weights[row][mapping[label]] / durations[row]
                                                          if mapping[label] is not None else None)
                                                 for row, label in enumerate(labels)})
    evidence["ambiguous_source_labels"] = [label for label, slot in mapping.items() if slot is None]
    evidence["weak_source_labels_below05"] = [label for label, value in evidence["selected_mean_probabilities"].items()
                                              if value is not None and value <= 0.5]
    return mapping, evidence


def compose(asr, diarizer, posterior, assignment="native160ms"):
    if asr["fixture_id"] != diarizer["fixture_id"] or asr["status"] != "complete" or diarizer["status"] != "complete":
        raise ValueError("combo requires complete results for one identical fixture")
    if abs(asr["audio_duration"] - diarizer["audio_duration"]) > 1e-6:
        raise ValueError("audio durations differ")
    if not asr.get("runtime", {}).get("audio_sha256") or asr["runtime"]["audio_sha256"] != diarizer["runtime"]["audio_sha256"]:
        raise ValueError("source audio hash differs or is missing")
    info = diarizer["posterior"]
    if len(posterior) != (info["frames"] - info["base_frame"]) * info["speakers"]:
        raise ValueError("posterior shape differs from its receipt")
    result = copy.deepcopy(asr)
    result["model"] = "NVIDIA3.5Transcribe+3Diar:native160ms-word-reassignment"
    result["segments"] = copy.deepcopy(diarizer["segments"])
    result["source_asr_words"] = copy.deepcopy(asr["words"])
    diagnostics = dict(unknown_words=0, low_activity_words=0, overlap_candidate_words=0,
                       tied_top_words=0, extrapolated_words=0)
    mapping, mapping_evidence = (global_coactivity_mapping(asr, posterior, info)
                                if assignment == "global-coactivity" else (None, None))
    for word in result["words"]:
        if not 0 <= word["start"] <= word["end"] <= asr["audio_duration"]:
            raise ValueError("word outside complete fixture")
        if mapping is None:
            best, means, extrapolated = assign_word(word["start"], word["end"], posterior,
                                                    info["speakers"], info["frame_seconds"], info["base_frame"])
        else:
            best, means, extrapolated = mapping.get(word.get("speaker")), [], False
        word["source_speaker"] = word.get("speaker")
        word["speaker"] = "unknown" if best is None else f"nemo3:{best}"
        if mapping is None:
            word["assignment_mean_probabilities"] = means
            word["assignment_active_slots_above05"] = [i for i, value in enumerate(means) if value > 0.5]
        else:
            word["assignment_method"] = "global-coactivity"
        diagnostics["unknown_words"] += best is None
        diagnostics["low_activity_words"] += bool(means) and max(means) <= 0.5
        diagnostics["overlap_candidate_words"] += len(word.get("assignment_active_slots_above05", [])) > 1
        diagnostics["tied_top_words"] += bool(means) and means.count(max(means)) > 1
        diagnostics["extrapolated_words"] += extrapolated
    result["runtime"] = dict(audio_sha256=asr["runtime"]["audio_sha256"],
                              algorithm="native onset anchored min(duration,160ms) posterior argmax; lowest slot wins ties",
                              native_source="abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8",
                              assignment_threshold_gate=None, anchor_frames=16,
                              diagnostics=diagnostics,
                              source_asr_runtime=asr["runtime"], source_diarizer_runtime=diarizer["runtime"])
    if mapping is not None:
        result["model"] = "NVIDIA3.5Transcribe+3Diar:global-coactivity-bijection"
        result["runtime"].update(algorithm="one whole-fixture injective activity/posterior overlap mapping; retain source word streams",
                                  source_to_target_mapping=mapping, mapping_evidence=mapping_evidence,
                                  experimental=True, anchor_frames=None)
        for key in diagnostics:
            if key != "unknown_words":
                diagnostics[key] = None
    result["posterior"] = info
    if diagnostics["unknown_words"]:
        result["status"] = "partial"
    result["limitations"] = [
        "Experimental composition, not the official0.6B masked-ASR pipeline.",
        ("Activity overlap is preserved; native word argmax emits one speaker even in uncertain or overlapping regions."
         if mapping is None else "Global coactivity mapping preserves original speaker streams; ambiguous mappings remain unknown."),
        "Original lexical text, word order, aligned/point timestamps and source speakers are preserved separately.",
        ("Standalone3 completed strict actual scheduled-operation GPU checks; the composition remains experimental."
         if diarizer.get("runtime", {}).get("strict_execution_verified") is True else
         "Standalone3 receipt has no strict placement proof; this result does not qualify production GPU provenance.")]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asr-result", type=Path, required=True)
    parser.add_argument("--asr-raw", type=Path, required=True,
                        help="Unmodified native CLI JSON or schema2 call transcript retaining raw_model_text")
    parser.add_argument("--diar-result", type=Path, required=True)
    parser.add_argument("--assignment", choices=("native160ms", "global-coactivity"), default="native160ms")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asr, diar = json.loads(args.asr_result.read_text()), json.loads(args.diar_result.read_text())
    path = args.diar_result.parent / diar["posterior"]["file"]
    if sha256(path) != diar["posterior"]["sha256"]:
        raise ValueError("posterior bytes differ from immutable source receipt")
    posterior = array("f", path.read_bytes())
    if sys.byteorder != "little":
        posterior.byteswap()
    result = compose(asr, diar, posterior, args.assignment)
    original = json.loads(args.asr_raw.read_text())
    raw_text = original.get("raw_model_text", original.get("speechlm", {}).get("text"))
    if asr.get("words") and (not isinstance(raw_text, str) or not raw_text.strip()):
        raise ValueError("original native decoder text is unavailable")
    result["raw_model_text"] = raw_text
    result["text"] = original.get("text", asr.get("text", ""))
    result["runtime"].update(adapter_sha256=sha256(__file__), argv=sys.argv,
                              source_asr_sha256=sha256(args.asr_result),
                              source_asr_raw_sha256=sha256(args.asr_raw),
                              source_diarizer_sha256=sha256(args.diar_result))
    write_json(args.output, result)
