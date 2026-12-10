#!/usr/bin/env python3
"""Run a benchmark script with installed ROCm libraries and an isolated venv.

Reads only static makeWrapper export values and the one-line library setup
hook as data. It never sources the package launcher or mutates a live venv.
Create the scratch venv separately; GPU scheduling belongs to the caller.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import os
from pathlib import Path
import re


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", choices=("modern", "streaming"), required=True)
    parser.add_argument("--venv", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a Python script or -c command is required after --")
    wrapper = Path("/etc/profiles/per-user/tom/bin/call-diarize").resolve(strict=True)
    text = wrapper.read_text()
    exports = {}
    for key in ("CALL_DIARIZE_TORCH_ROOT", "CALL_DIARIZE_PYTHONPATH", "CALL_DIARIZE_PYTHON"):
        matches = re.findall(r"^export " + key + r"=('.*')$", text, re.MULTILINE)
        if len(matches) != 1:
            raise RuntimeError(f"installed wrapper does not contain one static {key} value")
        exports[key] = ast.literal_eval(matches[0])
    torch_root = Path(exports["CALL_DIARIZE_TORCH_ROOT"])
    hook = (torch_root / "nix-support/setup-hook").read_text()
    match = re.fullmatch(r'export LD_LIBRARY_PATH="([^"$]+)\$\{LD_LIBRARY_PATH:\+:\$LD_LIBRARY_PATH\}"\s*', hook)
    if match is None:
        raise RuntimeError("ROCm setup hook changed; inspect it before updating this data reader")
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = match.group(1) + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    if args.family == "modern":
        paths = list(torch_root.glob("lib/python*/site-packages"))
        if len(paths) != 1:
            raise RuntimeError("ROCm package has ambiguous Python site-packages")
        env["PYTHONPATH"] = str(paths[0])
        default_venv = Path("/tmp/gufo-diarization-bench/nemotron-reference-venv")
    else:
        env["PYTHONPATH"] = exports["CALL_DIARIZE_PYTHONPATH"]
        default_venv = Path("/tmp/gufo-diarization-bench/vibevoice-venv")
    env.update(PYTHONNOUSERSITE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               HF_DATASETS_OFFLINE="1", TOKENIZERS_PARALLELISM="false",
               DIARIZATION_BENCH_RUNTIME_WRAPPER=str(wrapper),
               DIARIZATION_BENCH_RUNTIME_WRAPPER_SHA256=hashlib.sha256(text.encode()).hexdigest())
    python = (args.venv or default_venv) / "bin/python"
    if not python.is_file():
        raise RuntimeError(f"scratch Python environment is missing: {python}")
    os.execve(str(python), [str(python), *command], env)


if __name__ == "__main__":
    main()
