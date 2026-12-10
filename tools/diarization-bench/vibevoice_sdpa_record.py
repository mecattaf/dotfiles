#!/usr/bin/env python3
"""Finite reference-only observation of Torch's actual SDPA dispatch.

Run under the coordinator GPU lock: --output NEW.json -- ADAPTER.py ARGS...
The first prefill/decode geometries execute exactly once under a CPU operator
profiler; all remaining calls use the unchanged native Torch operation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or args.output.exists():
        parser.error("needs ADAPTER.py and a new output file")
    import torch
    import torch.nn.functional as functional
    if not torch.version.hip or not torch.cuda.is_available():
        raise RuntimeError("reference dispatch observation requires ROCm GPU")
    device_name = torch.cuda.get_device_name()
    original = functional.scaled_dot_product_attention
    seen, observations = set(), []

    def observe(*values, **options):
        query, key, value = values[:3]
        def option(name, offset, default):
            return options.get(name, values[offset] if len(values) > offset else default)
        mask = option("attn_mask", 3, None)
        dropout = option("dropout_p", 4, 0.)
        causal = option("is_causal", 5, False)
        scale, gqa = options.get("scale"), options.get("enable_gqa", False)
        signature = (query.shape[-2], query.shape[1], key.shape[1], mask is None,
                     bool(causal), bool(gqa), str(query.dtype))
        if signature in seen or len(observations) >= 4:
            return original(*values, **options)
        seen.add(signature)
        record = {
            "query_shape": list(query.shape), "key_shape": list(key.shape),
            "value_shape": list(value.shape), "query_stride": list(query.stride()),
            "key_stride": list(key.stride()), "mask_shape": None if mask is None else list(mask.shape),
            "dtype": str(query.dtype), "causal": bool(causal), "enable_gqa": bool(gqa),
            "scale": scale, "dropout": dropout,
        }
        observations.append(record)
        try:
            record["fused_sdp_choice"] = int(torch.ops.aten._fused_sdp_choice.default(
                query, key, value, mask, dropout, causal, scale=scale, enable_gqa=gqa))
        except Exception as error:
            record["choice_observation_error"] = str(error)
        # Operator names identify the path actually executed, beyond available
        # backend flags or a configured preference. This does not rerun it.
        with torch.profiler.profile(activities=[torch.profiler.ProfilerActivity.CPU]) as profile:
            result = original(*values, **options)
            torch.cuda.synchronize()
        record["operators"] = sorted({entry.key for entry in profile.key_averages()
                                      if any(name in entry.key for name in
                                             ("scaled_dot_product", "flash", "bmm", "softmax"))})
        return result

    functional.scaled_dot_product_attention = observe
    outer_argv = sys.argv[:]
    outer_path = sys.path[:]
    try:
        sys.argv = command
        sys.path.insert(0, str(Path(command[0]).resolve().parent))
        runpy.run_path(command[0], run_name="__main__")
    finally:
        functional.scaled_dot_product_attention = original
        sys.argv = outer_argv
        sys.path = outer_path
        args.output.parent.mkdir(parents=True, exist_ok=True)
        report = {
            "torch": torch.__version__, "torch_git": torch.version.git_version,
            "rocm": torch.version.hip, "device": device_name,
            "wrapper_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "command": command, "observations": observations,
            "measurement_note": "First geometries include CPU profiler/synchronization overhead; no operation repeated",
        }
        with args.output.open("x") as output:
            json.dump(report, output, indent=2, allow_nan=False)
            output.write("\n")


if __name__ == "__main__":
    main()
