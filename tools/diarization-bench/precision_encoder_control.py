#!/usr/bin/env python3
"""Regenerate the native F16/CTC sidecar and compare headers/tensor bytes."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys


def sha(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("source", "nemo-source", "llama-source", "output-dir", "original"):
        parser.add_argument("--" + argument, required=True, type=Path)
    parser.add_argument("--compare-existing", action="store_true",
                        help="compare a retained completed conversion without rewriting it")
    parser.add_argument("--weight-type", choices=("fp16", "f32"), default="fp16")
    parser.add_argument("--source-lock", type=Path)
    parser.add_argument("--memory-max-bytes", type=int)
    args = parser.parse_args()
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:4])
    os.nice(19)
    sys.path[:0] = [str(args.nemo_source), str(args.llama_source / "gguf-py")]
    import gguf
    import numpy as np
    import torch
    from conversion import pee, ctc_timestamp
    from conversion.salm import checkpoint_id, ctc_checkpoint
    from conversion.salm_encoder import write_encoder_file
    from precision_convert import memory_receipt
    torch.set_num_threads(4)
    memory_before = memory_receipt()
    if args.memory_max_bytes is not None:
        assert memory_before["memory.max"] == str(args.memory_max_bytes)
        assert memory_before["memory.swap.max"] == "0"
    identity = checkpoint_id(args.source)
    name = "NVIDIA-Nemotron-3.5-Transcribe-30B-A4B"
    raw = args.output_dir / "encoder.gguf"
    ctc = args.output_dir / "ctc.gguf"
    label = "F16" if args.weight_type == "fp16" else "F32"
    output = args.output_dir / f"{name}-Encoder-{label}.gguf"
    if args.compare_existing:
        assert output.is_file()
    else:
        args.output_dir.mkdir(parents=True, exist_ok=False)
        pee.convert(args.source, raw, args.weight_type)
        ctc_source = ctc_checkpoint(args.source)
        assert ctc_source is not None
        ctc_timestamp.convert(ctc_source, ctc, name)
        write_encoder_file(raw, ctc, output, name=f"{name} Encoder {label}", checkpoint_id=identity)
    old = gguf.GGUFReader(str(args.original))
    new = gguf.GGUFReader(str(output))
    previous = {tensor.name: tensor for tensor in old.tensors}
    current = {tensor.name: tensor for tensor in new.tensors}
    differences = []
    precision_changes = []
    for key in sorted(set(previous) | set(current)):
        a, b = previous.get(key), current.get(key)
        if a is None or b is None:
            differences.append({"tensor": key, "reason": "missing tensor"})
        elif (args.weight_type == "f32" and a.tensor_type.name == "F16"
              and b.tensor_type.name == "F32" and a.shape.tolist() == b.shape.tolist()):
            promoted = a.data.astype(np.float32)
            delta = np.abs(promoted.astype(np.float64) - b.data.astype(np.float64))
            precision_changes.append({"tensor": key, "from": "F16", "to": "F32",
                "value_count": int(promoted.size), "different_values": int(np.count_nonzero(promoted != b.data)),
                "max_absolute": float(delta.max(initial=0))})
        elif a.tensor_type != b.tensor_type or a.shape.tolist() != b.shape.tolist():
            differences.append({"tensor": key, "reason": "type/shape mismatch"})
        elif hashlib.sha256(a.data).hexdigest() != hashlib.sha256(b.data).hexdigest():
            differences.append({"tensor": key, "reason": "payload mismatch"})
    metadata = []
    for key in sorted(set(old.fields) | set(new.fields)):
        if key.startswith("GGUF."):
            continue
        a = old.get_field(key).contents() if old.get_field(key) else None
        b = new.get_field(key).contents() if new.get_field(key) else None
        if a != b:
            metadata.append({"key": key, "old": a, "new": b})
    report = {"source_checkpoint_id": identity, "original": str(args.original),
              "candidate": str(output), "original_sha256": sha(args.original),
              "candidate_sha256": sha(output), "tensor_count": len(previous),
              "all_tensor_payloads_identical": not differences,
              "tensor_differences": differences, "metadata_differences": metadata,
              "weight_type": args.weight_type,
              "original_type_counts": dict(Counter(t.tensor_type.name for t in old.tensors)),
              "candidate_type_counts": dict(Counter(t.tensor_type.name for t in new.tensors)),
              "storage_precision_changes": precision_changes,
              "unchanged_storage_tensors_identical": not differences,
              "forced_f16_tensors": [t.name for t in new.tensors if t.tensor_type.name == "F16"],
              "argv": sys.argv, "source_path": str(args.source),
              "nemo_source": str(args.nemo_source), "llama_source": str(args.llama_source),
              "memory_before": memory_before, "memory_after": memory_receipt(),
              "scope": "native storage precision diagnostic; no text decoding or new ASR quality claim"}
    if args.source_lock:
        lock = json.loads(args.source_lock.read_text())
        report["source_lock_sha256"] = sha(args.source_lock)
        report["source"] = lock["source"]
    report["all_tensor_payloads_identical"] = not differences and not precision_changes
    output.chmod(0o444)
    with (args.output_dir / "comparison.json").open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(json.dumps({key: report[key] for key in (
        "source_checkpoint_id", "candidate_sha256", "tensor_count",
        "all_tensor_payloads_identical", "metadata_differences")}))
    if differences:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
