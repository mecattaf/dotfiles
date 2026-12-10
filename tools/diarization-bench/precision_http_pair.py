#!/usr/bin/env python3
"""Finite precision control: reuse one owned native server for fixed fixtures.

Run inside the existing GPU lock. Artifact hashes come from verified conversion
and NAS archive receipts; this does not reread a 66 GB model just for identity.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
import urllib.error
import urllib.request
import wave

from gufo_http_check import sha256


def identity(path):
    value = path.stat()
    return [value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns,
            value.st_ctime_ns, value.st_mode]


def write_once(path, value):
    with path.open("x") as output:
        json.dump(value, output, indent=2, allow_nan=False)
        output.write("\n")
    path.chmod(0o444)


def memory_capacity(precision):
    available = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                         if line.startswith("MemAvailable:"))) * 1024
    device = Path("/sys/class/drm/renderD128/device")
    total = int((device / "mem_info_gtt_total").read_text())
    used = int((device / "mem_info_gtt_used").read_text())
    minimum_available = {"IQ4_NL": 48, "Q8_0": 64, "BF16": 96}[precision] * 1024**3
    minimum_gtt = {"IQ4_NL": 32, "Q8_0": 48, "BF16": 80}[precision] * 1024**3
    assert available >= minimum_available, "insufficient measured RAM headroom"
    assert total - used >= minimum_gtt, "insufficient measured GPU-addressable memory headroom"
    return {"mem_available_bytes": available, "gtt_total_bytes": total,
            "gtt_used_bytes": used, "minimum_available_bytes": minimum_available,
            "minimum_free_gtt_bytes": minimum_gtt}


def artifact_identity(args):
    source = json.loads(args.source_receipt.read_text())
    archive = json.loads(args.archive_receipt.read_text())
    assert source["status"] == "complete"
    assert source["phase"] == {"BF16": "bf16", "Q8_0": "q8", "IQ4_NL": "q4"}[args.decoder_precision]
    assert archive["source_receipt_sha256"] == sha256(args.source_receipt)
    assert archive["sha256"] == source["output_sha256"]
    assert archive["checkpoint_id"] == source["checkpoint_id"]
    assert archive["encoder_sha256"] == source["encoder_sha256"]
    assert archive["bytes"] == source["output_bytes"] == args.model.stat().st_size
    assert archive["name"] == args.model.name
    assert args.model.stat().st_mode & 0o222 == 0
    headers = json.loads(args.header_receipt.read_text())
    header = next(row for row in headers if Path(row["path"]).name == args.model.name)
    assert header["metadata"]["nemo_speech.checkpoint_id"] == source["checkpoint_id"]
    assert header["tensor_count"] == source["tensor_count"]
    assert header["tensor_type_counts"] == source["tensor_type_counts"]
    encoder = args.model.parent / header["metadata"]["nemo_speech.speech_model"]
    assert encoder.is_file()
    return {"model_sha256": source["output_sha256"],
            "encoder_sha256": source["encoder_sha256"],
            "checkpoint_id": source["checkpoint_id"], "source": source["source"],
            "source_safetensors_sha256": next(row["oid"] for row in source["source_files"]
                                              if row["path"] == "model.safetensors"),
            "source_receipt_sha256": sha256(args.source_receipt),
            "archive_receipt_sha256": sha256(args.archive_receipt),
            "header_receipt_sha256": sha256(args.header_receipt),
            "header": header["metadata"], "tensor_type_counts": source["tensor_type_counts"],
            "model_identity_before": identity(args.model),
            "encoder_identity_before": identity(encoder), "encoder_path": str(encoder),
            "hash_verification_scope": archive["verification_scope"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("binary", "model", "source-receipt", "archive-receipt",
                     "header-receipt", "client-source", "client-receipt", "session-output"):
        parser.add_argument("--" + argument, required=True, type=Path)
    parser.add_argument("--fixture", action="append", nargs=3, required=True,
                        metavar=("ID", "WAV", "OUTPUT"))
    parser.add_argument("--decoder-precision", required=True, choices=("IQ4_NL", "Q8_0", "BF16"))
    parser.add_argument("--context", type=int, default=32768)
    parser.add_argument("--startup-timeout", type=float, default=900)
    args = parser.parse_args()
    assert len(args.fixture) in (1, 2), "bounded single fixture or overlap/whole pair only"
    assert args.context == 32768 and args.startup_timeout > 0
    proof = artifact_identity(args)
    client_files = json.loads(args.client_receipt.read_text())
    actual_client_files = {str(path.relative_to(args.client_source)) for path in args.client_source.rglob("*")
                           if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"}
    assert set(client_files) == actual_client_files, "client source inventory changed"
    assert all(sha256(args.client_source / name) == digest for name, digest in client_files.items())
    client_hash = sha256(args.client_receipt)
    binary_hash = sha256(args.binary)
    native_binary = args.binary.with_name(".gufo-wrapped")
    native_hash = sha256(native_binary) if native_binary.is_file() else binary_hash
    revision = (f"precision-control-v1:binary={binary_hash};model={proof['model_sha256']};"
                f"encoder={proof['encoder_sha256']};checkpoint={proof['checkpoint_id']};"
                f"source={proof['source_safetensors_sha256']};client={client_hash};native={native_hash}")
    fixtures = []
    assert len({row[2] for row in args.fixture}) == len(args.fixture)
    for fixture_id, audio_name, output_name in args.fixture:
        audio, output = Path(audio_name), Path(output_name)
        assert audio.is_file() and not output.exists()
        with wave.open(str(audio), "rb") as wav:
            duration = wav.getnframes() / wav.getframerate()
        fixtures.append((fixture_id, audio, output, duration))
    args.session_output.mkdir(parents=True, exist_ok=False)
    for _, audio, output, _ in fixtures:
        (output / "call").mkdir(parents=True, exist_ok=False)
        shutil.copy2(audio, output / "call/mix.wav")
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    argv = [str(args.binary), "serve", "asr", "--model", str(args.model),
            "--context", str(args.context), "--served-model-name", "nemotron-3.5-transcribe",
            "--host", "127.0.0.1", "--port", str(port),
            "--max-request-bytes", "536870912"]
    session = {"argv": argv, "binary_sha256": binary_hash, "artifact_proof": proof,
               "memory_capacity_before": memory_capacity(args.decoder_precision),
               "native_executable": str(native_binary if native_binary.is_file() else args.binary),
               "native_executable_sha256": native_hash,
               "client_source": str(args.client_source), "client_files_receipt_sha256": client_hash,
               "configured_revision": revision, "context": args.context, "prompt": "",
               "language": "en", "temperature": 0, "decoder_precision": args.decoder_precision,
               "startup_timeout_seconds": args.startup_timeout,
               "fixtures": [{"id": row[0], "audio": str(row[1]), "output": str(row[2]),
                             "audio_sha256": sha256(row[1])} for row in fixtures],
               "scope": "one owned native Gufo server; fixed sequential fixtures, model reused"}
    write_once(args.session_output / "request.json", session)
    sys.path.insert(0, str(args.client_source))
    from call_diarize.gufo import execute
    fixture_receipts = []
    server = None
    started = time.monotonic()
    try:
        with (args.session_output / "server.stdout.log").open("xb") as stdout, (
                args.session_output / "server.stderr.log").open("xb") as stderr:
            server = subprocess.Popen(argv, stdout=stdout, stderr=stderr)
            while True:
                if server.poll() is not None:
                    raise RuntimeError(f"owned Gufo server exited {server.returncode}")
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/ready", timeout=1) as response:
                        if response.status == 200:
                            break
                except (OSError, urllib.error.HTTPError):
                    pass
                if time.monotonic() - started > args.startup_timeout:
                    raise TimeoutError("owned Gufo startup deadline exceeded")
                time.sleep(0.2)
            session["ready_seconds"] = time.monotonic() - started
            for index, (fixture_id, audio, output, duration) in enumerate(fixtures):
                receipt = {"fixture_id": fixture_id, "duration": duration,
                           "audio_sha256": sha256(audio), "server_reused": index > 0,
                           "startup_seconds": session["ready_seconds"] if index == 0 else 0,
                           "session_output": str(args.session_output),
                           "configured_revision": revision, "artifact_proof": proof,
                           "context": args.context, "prompt": "", "decoder_precision": args.decoder_precision}
                fixture_receipts.append((output, receipt))
                request_started = time.monotonic()
                options = SimpleNamespace(call_dir=output / "call", asr_timeout=3600,
                    asr_max_tokens=None, gufo_output_dir=None, gufo_publish=True,
                    asr_endpoint=f"http://127.0.0.1:{port}", asr_model="nemotron-3.5-transcribe",
                    asr_revision=revision, force=False)
                receipt["producer_exit_code"] = execute(options, "")
                cache = json.loads((output / "call/asr-raw-gufo/mix.response.json").read_text())
                manifest = json.loads((output / "call/asr-raw-gufo/manifest.json").read_text())
                value = cache["response"]
                receipt.update(http_seconds=cache["http"]["wall_seconds"],
                               producer_seconds=time.monotonic() - request_started,
                               max_tokens=cache["request"]["max_tokens"], qualified=manifest["qualified"],
                               native_timings=value.get("timings"),
                               inference_provenance=value.get("inference_provenance"),
                               incomplete=value.get("incomplete"), unaligned_words=value.get("unaligned_words"),
                               alignment_status=value.get("alignment_status"))
                assert identity(args.model) == proof["model_identity_before"], "model changed during inference"
                assert identity(Path(proof["encoder_path"])) == proof["encoder_identity_before"]
                result = {"schema_version": 1, "fixture_id": fixture_id,
                          "model": f"gufo-http:nemotron-3.5-transcribe:{args.decoder_precision}/F16",
                          "timing_kind": value["segment_timestamp_source"],
                          "word_timing_kind": value["word_timestamp_source"],
                          "status": "partial" if value.get("incomplete") else "complete",
                          "produces_text": True, "audio_duration": duration, "covered_until": duration,
                          "segments": value["segments"], "words": [
                              {"start": word["start"], "end": word["end"],
                               "speaker": word["speaker"], "text": word["word"]} for word in value["words"]],
                          "runtime": receipt}
                write_once(output / "result.json", result)
                if receipt["producer_exit_code"] or not manifest["qualified"]:
                    raise RuntimeError(f"post-call producer did not qualify {fixture_id}")
    except BaseException as error:
        session["error"] = {"type": type(error).__name__, "message": str(error)}
        if fixture_receipts:
            fixture_receipts[-1][1]["error"] = session["error"]
        raise
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=15)
            session["server_exit_code"] = server.returncode
        session["total_seconds"] = time.monotonic() - started
        session["model_identity_after"] = identity(args.model)
        session["encoder_identity_after"] = identity(Path(proof["encoder_path"]))
        for output, receipt in fixture_receipts:
            write_once(output / "receipt.json", receipt)
        write_once(args.session_output / "receipt.json", session)
    print(args.session_output / "receipt.json")


if __name__ == "__main__":
    main()
