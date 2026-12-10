#!/usr/bin/env python3
"""Finite CPU conversion using pinned NVIDIA/llama.cpp source tools.

Run on compute through runtime-test, nice -n19, with all weights/output on NAS.
The NAS library-fetch manifest verifies the full source checkpoint SHA256.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


SOURCE_REVISION = "16ec754cea39dacada9cf72aa512a47618e5e761"
NEMO_REVISION = "abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8"
LLAMA_REVISION = "bd4f514db14d87fded667787a7a963bfbaa98e89"
NAME = "NVIDIA-Nemotron-3.5-Transcribe-30B-A4B"
ENCODER_SHA256 = "4221029c8a565c4a80c507ffa760c716e595acf663f9f4273ce69910050e7ba2"
SHIPPED_ENCODER_SHA256 = "98b97e3b591a268229762fed39b7cbb26a322aa89a15f0bbee49d340bbdf6fe1"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def exclusive_json(path, value):
    with path.open("x") as output:
        json.dump(value, output, indent=2)
        output.write("\n")


def sealed_identity(path):
    info = path.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode]


def memory_receipt():
    group = next(line.split(":", 2)[2] for line in Path("/proc/self/cgroup").read_text().splitlines()
                 if line.startswith("0::"))
    directory = Path("/sys/fs/cgroup") / group.lstrip("/")
    return {"cgroup": group, **{
        name: (directory / name).read_text().strip() for name in (
            "memory.max", "memory.swap.max", "memory.current", "memory.peak", "memory.events")}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=("bf16", "q8", "q4"))
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--source-lock", required=True, type=Path)
    parser.add_argument("--nemo-source", required=True, type=Path)
    parser.add_argument("--llama-source", required=True, type=Path)
    parser.add_argument("--encoder", required=True, type=Path)
    parser.add_argument("--encoder-comparison", required=True, type=Path)
    parser.add_argument("--bf16-dir", required=True, type=Path)
    parser.add_argument("--bf16-archive", type=Path,
                        help="NAS SHA256 archive receipt for a verified copy of the sealed BF16 control")
    parser.add_argument("--q8-dir", required=True, type=Path)
    parser.add_argument("--q4-dir", type=Path)
    parser.add_argument("--quantizer", required=True, type=Path)
    parser.add_argument("--memory-max-bytes", required=True, type=int)
    args = parser.parse_args()
    allowed = sorted(os.sched_getaffinity(0))[:4]
    os.sched_setaffinity(0, allowed)
    os.nice(19)
    os.environ.update(OMP_NUM_THREADS="4", MKL_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4",
                      ROCR_VISIBLE_DEVICES="", HIP_VISIBLE_DEVICES="", CUDA_VISIBLE_DEVICES="",
                      PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    sys.path[:0] = [str(args.nemo_source), str(args.llama_source / "gguf-py")]
    import gguf
    import numpy
    import torch
    import transformers
    from conversion.salm import checkpoint_id, decoder_keys, stage, tensor_rules
    torch.set_num_threads(4)
    initial_memory = memory_receipt()
    assert initial_memory["memory.max"] == str(args.memory_max_bytes)
    assert initial_memory["memory.swap.max"] == "0"
    assert transformers.__version__ == "5.5.1", transformers.__version__
    lock = json.loads(args.source_lock.read_text())
    assert lock["source"]["revision"] == SOURCE_REVISION
    for entry in lock["files"]:
        path = args.source / entry["path"]
        assert path.stat().st_size == entry["bytes"], path
        if entry["bytes"] < 32 * 1024 * 1024:
            assert sha256(path) == entry["oid"], path
    assert sha256(args.encoder) == ENCODER_SHA256
    # Quantization reads the already sealed BF16 GGUF, not the original HF
    # checkpoint. Bind that measured conversion receipt instead of performing
    # thousands of random NFS reads of an input this phase never consumes.
    if args.phase == "bf16":
        identity = checkpoint_id(args.source)
    else:
        preceding = json.loads((args.bf16_dir / "bf16.receipt.json").read_text())
        assert preceding["status"] == "complete"
        assert preceding["source_lock_sha256"] == sha256(args.source_lock)
        assert preceding["source"] == lock["source"] and preceding["source_files"] == lock["files"]
        assert preceding["encoder_sha256"] == ENCODER_SHA256
        bf16_header = gguf.GGUFReader(str(args.bf16_dir / f"{NAME}-BF16.gguf"))
        identity = bf16_header.get_field("nemo_speech.checkpoint_id").contents()
        assert identity == preceding["checkpoint_id"]
        del bf16_header
    encoder_comparison = json.loads(args.encoder_comparison.read_text())
    assert encoder_comparison["all_tensor_payloads_identical"] is True
    assert encoder_comparison["tensor_count"] == 886
    assert encoder_comparison["original_sha256"] == SHIPPED_ENCODER_SHA256
    assert encoder_comparison["candidate_sha256"] == ENCODER_SHA256
    assert encoder_comparison["source_checkpoint_id"] == identity
    assert encoder_comparison["metadata_differences"] == [{
        "key": "nemo_speech.checkpoint_id",
        "old": "6942838dfde721a612b0bc7f8a49c374", "new": identity}]
    encoder = gguf.GGUFReader(str(args.encoder))
    assert encoder.get_field("nemo_speech.checkpoint_id").contents() == identity
    del encoder
    bf16 = args.bf16_dir / f"{NAME}-BF16.gguf"
    q8 = args.q8_dir / f"{NAME}-Q8_0.gguf"
    if args.phase == "q4":
        assert args.q4_dir is not None, "--q4-dir is required for q4"
    output = (bf16 if args.phase == "bf16" else q8 if args.phase == "q8"
              else args.q4_dir / f"{NAME}-IQ4_NL.gguf")
    output.parent.mkdir(parents=True, exist_ok=True)
    assert not output.exists(), f"retain existing output: {output}"
    paired_encoder = output.parent / args.encoder.name
    if not paired_encoder.exists():
        paired_encoder.symlink_to(os.path.relpath(args.encoder, output.parent))
    assert paired_encoder.resolve() == args.encoder.resolve()
    if args.phase == "bf16":
        staging = args.bf16_dir / "native-hf-stage"
        assert not staging.exists(), f"retain existing stage: {staging}"
        stage(args.source, staging)
        keys = decoder_keys(NAME, identity, "f16")
        command = [sys.executable, str(args.nemo_source / "conversion/salm_decoder_hf.py"),
                   str(args.llama_source), str(staging), "--outfile", str(output),
                   "--outtype", "bf16", "--model-name", f"{NAME} BF16",
                   *[argument for key in keys for argument in ("--nemo-speech-key", key)]]
    else:
        assert bf16.is_file()
        control = json.loads((args.bf16_dir / "bf16.receipt.json").read_text())
        assert control["status"] == "complete"
        bf16_identity = sealed_identity(bf16)
        if args.bf16_archive:
            archive = json.loads(args.bf16_archive.read_text())
            assert archive["source_receipt_sha256"] == sha256(args.bf16_dir / "bf16.receipt.json")
            assert archive["sha256"] == control["output_sha256"]
            assert archive["bytes"] == control["output_bytes"] == bf16.stat().st_size
            assert archive["name"] == bf16.name
            assert bf16.stat().st_mode & 0o222 == 0, "archived BF16 must be sealed read-only"
        else:
            assert bf16_identity == control["sealed_identity"], "BF16 control changed after hashing"
        # Match NVIDIA's IQ4_NL profile except routed experts become Q8_0.
        # Embeddings/output stay BF16; this avoids introducing a second change.
        precision = "q8_0" if args.phase == "q8" else "iq4_nl"
        rules = tensor_rules(precision, "q8_0")
        command = [str(args.quantizer),
                   "--max-buffer-size", "512",
                   "--override-kv", f"general.name=str:{NAME} {precision.upper()}",
                   *[argument for rule in rules for argument in ("--tensor-type", rule)],
                   str(bf16), str(output), "Q8_0", "4"]
    receipt = {"phase": args.phase, "argv": command, "source": lock["source"],
               "source_files": lock["files"], "full_source_verifier": "native NAS library-fetch SHA256",
               "source_lock_sha256": sha256(args.source_lock), "checkpoint_id": identity,
               "encoder_sha256": ENCODER_SHA256,
               "encoder_payload_comparison_sha256": sha256(args.encoder_comparison),
               "shipped_encoder_sha256": SHIPPED_ENCODER_SHA256,
               "nemo_revision": NEMO_REVISION,
               "llama_revision": LLAMA_REVISION, "nemo_source": str(args.nemo_source),
               "llama_source": str(args.llama_source), "cpu_affinity": allowed,
               "torch": torch.__version__, "numpy": numpy.__version__,
               "transformers": transformers.__version__, "lazy_conversion": True,
               "python": sys.executable, "output": str(output), "status": "requested"}
    receipt["memory_before"] = initial_memory
    receipt["native_writer"] = {"use_temp_file": False, "eager": False}
    if args.phase != "bf16":
        receipt["quantizer_files_sha256"] = {
            str(path.relative_to(args.quantizer.parent.parent)): sha256(path)
            for path in args.quantizer.parent.parent.rglob("*")
            if path.is_file() and not path.is_symlink()
            and (path == args.quantizer or ".so" in path.name or path.name == "CMakeCache.txt")}
        # The preceding phase sealed and hashed this owned artifact. Reuse its
        # receipt instead of reading another 66 GB over NFS before quantizing.
        receipt["bf16_sha256"] = control["output_sha256"]
        receipt["bf16_input_identity"] = bf16_identity
        if args.bf16_archive:
            receipt["bf16_archive_receipt_sha256"] = sha256(args.bf16_archive)
    exclusive_json(output.parent / f"{args.phase}.request.json", receipt)
    started = time.monotonic()
    child_env = os.environ.copy()
    if args.phase != "bf16":
        # This native executable carries its own Nix/build RPATH. Do not mix
        # the Python Torch library scope into its newer libc/compiler scope.
        child_env.pop("LD_LIBRARY_PATH", None)
    with (output.parent / f"{args.phase}.stdout.log").open("xb") as stdout, (
            output.parent / f"{args.phase}.stderr.log").open("xb") as stderr:
        status = subprocess.run(command, stdout=stdout, stderr=stderr, env=child_env).returncode
    receipt.update(exit_code=status, wall_seconds=time.monotonic() - started,
                   status="failed" if status else "complete")
    receipt["memory_after_conversion"] = memory_receipt()
    if status == 0:
        result = gguf.GGUFReader(str(output))
        assert result.get_field("nemo_speech.checkpoint_id").contents() == identity
        assert result.get_field("nemo_speech.speech_model").contents() == args.encoder.name
        receipt["tensor_type_counts"] = dict(Counter(t.tensor_type.name for t in result.tensors))
        receipt["tensor_count"] = len(result.tensors)
        del result
        receipt.update(output_bytes=output.stat().st_size, output_sha256=sha256(output))
        output.chmod(0o444)
        receipt["sealed_identity"] = sealed_identity(output)
        if args.phase != "bf16":
            assert sealed_identity(bf16) == bf16_identity, "BF16 control changed during quantization"
    exclusive_json(output.parent / f"{args.phase}.receipt.json", receipt)
    print(json.dumps({key: receipt[key] for key in ("phase", "status", "wall_seconds", "output")}))
    if status:
        raise SystemExit(status)


if __name__ == "__main__":
    main()
