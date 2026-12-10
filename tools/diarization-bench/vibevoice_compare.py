#!/usr/bin/env python3
"""Compare retained official and native component traces without a quality claim.

Finite arrays, matching geometry and greedy token parity are reported separately.
BF16 component error is diagnostic: this tool does not invent an acceptable
tolerance or turn a short token match into whole-recording qualification.
"""
from __future__ import annotations

import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import sys


def read_array(path: Path, code: str) -> array:
    result = array(code)
    result.frombytes(path.read_bytes())
    if sys.byteorder != "little":
        result.byteswap()
    return result


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--native", required=True, type=Path)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--source-manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    reference = json.loads((args.reference / "receipt.json").read_text())
    report = {
        "reference": str(args.reference), "native": str(args.native),
        "binary_sha256": digest(args.binary),
        "source_manifest_sha256": digest(args.source_manifest),
        "reference_receipt_sha256": digest(args.reference / "receipt.json"),
        "reference_dtype": reference["dtype"],
        "reference_noise": reference["captured_noise"], "components": {},
    }
    for name in ("acoustic", "semantic", "projected", "layer0", "logits"):
        x_path = args.reference / f"{name}.f32"
        y_path = args.native / f"{name}.f32"
        if digest(x_path) != reference["arrays"][name]["sha256"]:
            raise ValueError(f"reference {name} differs from its capture receipt")
        x, y = read_array(x_path, "f"), read_array(y_path, "f")
        expected = math.prod(reference["arrays"][name]["shape"])
        matching_shape = len(x) == len(y) == expected
        finite = all(map(math.isfinite, x)) and all(map(math.isfinite, y))
        result = {"reference_count": len(x), "native_count": len(y),
                  "matching_shape": matching_shape, "finite": finite,
                  "reference_sha256": digest(x_path), "native_sha256": digest(y_path)}
        if matching_shape and finite:
            squared = math.fsum((a - b) ** 2 for a, b in zip(x, y))
            norm = math.fsum(a * a for a in x)
            result.update(max_abs=max(abs(a - b) for a, b in zip(x, y)),
                          mean_abs=math.fsum(abs(a - b) for a, b in zip(x, y)) / len(x),
                          relative_l2=math.sqrt(squared / norm) if norm else None)
            if name == "logits":
                result.update(reference_argmax=max(range(len(x)), key=x.__getitem__),
                              native_argmax=max(range(len(y)), key=y.__getitem__))
        report["components"][name] = result
    teacher = read_array(args.reference / "teacher.u32", "I")
    generated = read_array(args.native / "generated.u32", "I")
    prefix = next((i for i, (a, b) in enumerate(zip(teacher, generated)) if a != b),
                  min(len(teacher), len(generated)))
    report["generation"] = {
        "reference_tokens": len(teacher), "native_tokens": len(generated),
        "equal_prefix_tokens": prefix, "byte_identical": teacher == generated,
        "reference_last_token": teacher[-1] if teacher else None,
        "native_last_token": generated[-1] if generated else None,
        "reference_sha256": digest(args.reference / "teacher.u32"),
        "native_sha256": digest(args.native / "generated.u32"),
    }
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, allow_nan=False)
        output.write("\n")
    print(json.dumps(report["generation"]))
    if not all(x["matching_shape"] and x["finite"] for x in report["components"].values()):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
