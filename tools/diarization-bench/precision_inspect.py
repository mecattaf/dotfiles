#!/usr/bin/env python3
"""Read GGUF headers through pinned gguf-py; never execute a model."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llama-source", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("models", type=Path, nargs="+")
    args = parser.parse_args()
    sys.path.insert(0, str(args.llama_source / "gguf-py"))
    import gguf
    result = []
    for path in args.models:
        reader = gguf.GGUFReader(str(path))
        selected = {key: reader.get_field(key).contents() for key in (
            "general.architecture", "general.name", "general.file_type",
            "nemotron_h_moe.block_count", "nemotron_h_moe.nextn_predict_layers",
            "nemo_speech.checkpoint_id", "nemo_speech.speech_model") if reader.get_field(key)}
        tokenizer = {key: value.contents() for key, value in reader.fields.items()
                     if key.startswith("tokenizer.")}
        result.append({"path": str(path), "bytes": path.stat().st_size, "metadata": selected,
                       "tensor_count": len(reader.tensors),
                       "tensor_type_counts": dict(Counter(t.tensor_type.name for t in reader.tensors)),
                       "embedding_output_tensors": [
                           {"name": t.name, "bytes": t.n_bytes, "type": t.tensor_type.name}
                           for t in reader.tensors if t.name in ("token_embd.weight", "output.weight")
                           or ".nextn." in t.name],
                       "largest_tensors": [{"name": t.name, "bytes": t.n_bytes, "type": t.tensor_type.name}
                                           for t in sorted(reader.tensors, key=lambda t: t.n_bytes, reverse=True)[:5]],
                       "tokenizer_metadata_sha256": hashlib.sha256(json.dumps(
                           tokenizer, sort_keys=True, ensure_ascii=False,
                           separators=(",", ":")).encode()).hexdigest(),
                       "tokenizer_field_sha256": {key: hashlib.sha256(json.dumps(
                           value, sort_keys=True, ensure_ascii=False,
                           separators=(",", ":")).encode()).hexdigest()
                           for key, value in tokenizer.items()}})
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x") as output:
            output.write(rendered)
        print(args.output)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
