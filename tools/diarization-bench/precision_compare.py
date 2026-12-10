#!/usr/bin/env python3
"""Compare exact stored GGUF tensor bytes using the pinned native reader.

Type selection applies to the original file. This can check unchanged dense
weights separately from expert weights deliberately changed by quantization.
It does not compare approximate dequantized values or infer a quality result.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("llama-source", "original", "candidate", "output"):
        parser.add_argument("--" + argument, required=True, type=Path)
    parser.add_argument("--types", nargs="+", default=[])
    args = parser.parse_args()
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:4])
    os.nice(19)
    sys.path.insert(0, str(args.llama_source / "gguf-py"))
    import gguf
    import numpy as np
    original = gguf.GGUFReader(str(args.original))
    candidate = gguf.GGUFReader(str(args.candidate))
    other = {tensor.name: tensor for tensor in candidate.tensors}
    original_names = {tensor.name for tensor in original.tensors}
    inventory_identical = original_names == set(other)
    results = []
    for a in original.tensors:
        if args.types and a.tensor_type.name not in args.types:
            continue
        b = other.get(a.name)
        item = {"name": a.name, "original_type": a.tensor_type.name,
                "shape": a.shape.tolist(), "bytes": a.n_bytes}
        if b is None:
            item["match"] = False
            item["reason"] = "missing tensor"
        else:
            item.update(candidate_type=b.tensor_type.name,
                        candidate_shape=b.shape.tolist(), candidate_bytes=b.n_bytes)
            item["original_payload_sha256"] = hashlib.sha256(a.data).hexdigest()
            item["candidate_payload_sha256"] = hashlib.sha256(b.data).hexdigest()
            item["match"] = (a.tensor_type == b.tensor_type
                             and a.shape.tolist() == b.shape.tolist()
                             and item["original_payload_sha256"] == item["candidate_payload_sha256"])
            if (not item["match"] and a.tensor_type.name == b.tensor_type.name == "F32"
                    and a.shape.tolist() == b.shape.tolist()):
                av, bv = a.data.reshape(-1), b.data.reshape(-1)
                finite = np.isfinite(av) & np.isfinite(bv)
                if finite.all():
                    delta = np.abs(av.astype(np.float64) - bv.astype(np.float64))
                    def ordered(values):
                        bits = values.view(np.uint32)
                        return np.where(bits >> 31, ~bits, bits ^ np.uint32(0x80000000)).astype(np.int64)
                    item["float32_delta"] = {
                        "different_values": int(np.count_nonzero(av != bv)),
                        "value_count": int(av.size), "max_absolute": float(delta.max(initial=0)),
                        "max_relative": float((delta / np.maximum(np.abs(av), np.finfo(np.float32).tiny)).max(initial=0)),
                        "max_ulp": int(np.abs(ordered(av) - ordered(bv)).max(initial=0))}
                else:
                    item["float32_delta"] = {"nonfinite_value_count": int(np.count_nonzero(~finite))}
        results.append(item)
    metadata = []
    for key in sorted(set(original.fields) | set(candidate.fields)):
        if key.startswith("GGUF."):
            continue
        a = original.get_field(key).contents() if original.get_field(key) else None
        b = candidate.get_field(key).contents() if candidate.get_field(key) else None
        if a != b:
            metadata.append({"key": key, "original": a, "candidate": b})
    report = {"original": str(args.original), "candidate": str(args.candidate),
              "selected_original_types": args.types or "all",
              "tensor_inventory_identical": inventory_identical,
              "candidate_only_tensors": sorted(set(other) - original_names),
              "original_only_tensors": sorted(original_names - set(other)),
              "compared_tensor_count": len(results), "all_selected_tensors_identical":
              bool(results) and all(item["match"] for item in results)
              and (bool(args.types) or inventory_identical),
              "tensors": results, "metadata_differences": metadata}
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
    print(json.dumps({"compared_tensor_count": len(results),
                      "all_selected_tensors_identical": report["all_selected_tensors_identical"],
                      "mismatching_tensor_count": sum(not item["match"] for item in results),
                      "output": str(args.output)}))
    if not report["all_selected_tensors_identical"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
