#!/usr/bin/env python3
"""Compare raw decoder logits under identical retained teacher prefixes.

No numerical tolerance or quality pass is inferred. This is a finite CPU
diagnostic; run it on the compute host, never through an inference service.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from vibevoice_compare import digest, read_array

VOCABULARY = 152064


def compare(reference: Path, native: Path) -> dict:
    receipt = json.loads((reference / "receipt.json").read_text())
    shape = receipt["arrays"]["teacher_logits"]["shape"]
    if len(shape) != 2 or shape[1] != VOCABULARY or not 0 < shape[0] <= 2048:
        raise ValueError("unsupported raw teacher logit geometry")
    reference_ids = read_array(reference / "teacher.u32", "I")
    forced = read_array(native / "teacher_input.u32", "I")
    selected = read_array(native / "teacher_greedy.u32", "I")
    x = read_array(reference / "teacher_logits.f32", "f")
    y = read_array(native / "teacher_logits.f32", "f")
    if digest(reference / "teacher.u32") != receipt["teacher_sha256"]:
        raise ValueError("reference teacher IDs differ from capture receipt")
    if digest(reference / "teacher_logits.f32") != receipt["arrays"]["teacher_logits"]["sha256"]:
        raise ValueError("reference raw logits differ from capture receipt")
    if not 0 < len(forced) <= shape[0] or forced != reference_ids[:len(forced)]:
        raise ValueError("native forced prefix differs from selected reference IDs")
    if len(selected) != len(forced) or len(x) != math.prod(shape) or len(y) != len(forced) * VOCABULARY:
        raise ValueError("native/reference teacher logit count mismatch")
    if not all(map(math.isfinite, x)) or not all(map(math.isfinite, y)):
        raise ValueError("non-finite teacher logits")
    steps = []
    for step, teacher in enumerate(forced):
        a = x[step * VOCABULARY:(step + 1) * VOCABULARY]
        b = y[step * VOCABULARY:(step + 1) * VOCABULARY]
        official = max(range(VOCABULARY), key=a.__getitem__)
        native_id = max(range(VOCABULARY), key=b.__getitem__)
        if native_id != selected[step]:
            raise ValueError("native raw logits do not reproduce exported greedy ID")
        second = max(value for i, value in enumerate(a) if i != official)
        diff2 = math.fsum((left - right) ** 2 for left, right in zip(a, b))
        norm2 = math.fsum(value * value for value in a)
        steps.append({
            "step": step, "teacher_id": teacher,
            "reference_argmax": official, "native_argmax": native_id,
            "reference_raw_argmax_matches_teacher": official == teacher,
            "native_argmax_matches_teacher": native_id == teacher,
            "reference_top2_margin": a[official] - second,
            "reference_teacher_minus_native_choice": a[teacher] - a[native_id],
            "native_teacher_minus_native_choice": b[teacher] - b[native_id],
            "teacher_logit_reference": a[teacher], "teacher_logit_native": b[teacher],
            "relative_l2": math.sqrt(diff2 / norm2) if norm2 else None,
            "max_abs": max(abs(left - right) for left, right in zip(a, b)),
        })
    return {
        "reference": str(reference), "native": str(native),
        "reference_receipt_sha256": digest(reference / "receipt.json"),
        "native_teacher_input_sha256": digest(native / "teacher_input.u32"),
        "native_logits_sha256": digest(native / "teacher_logits.f32"),
        "steps": steps,
        "teacher_steps": len(forced),
        "matching_argmax_steps": sum(row["native_argmax_matches_teacher"] for row in steps),
        "first_mismatch": next((row["step"] for row in steps if not row["native_argmax_matches_teacher"]), None),
        "interpretation": "Matched previous teacher IDs; raw logits, no tolerance/quality qualification",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--native", required=True, type=Path)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--source-manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = compare(args.reference, args.native)
    result["binary_sha256"] = digest(args.binary)
    result["source_manifest_sha256"] = digest(args.source_manifest)
    with args.output.open("x") as output:
        json.dump(result, output, indent=2, allow_nan=False)
        output.write("\n")
    print(json.dumps({key: result[key] for key in ("teacher_steps", "matching_argmax_steps", "first_mismatch")}))


if __name__ == "__main__":
    main()
