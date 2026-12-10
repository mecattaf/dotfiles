#!/usr/bin/env python3
"""Exercise a real Gufo ASR server and the post-call producer on public audio.

Run only under the shared GPU lock and runtime-test. This finite test owns and
terminates only its child server; no installed service is changed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
import urllib.error
import urllib.request
import wave


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--fixture-id", required=True)
    parser.add_argument("--call-package", type=Path, required=True)
    parser.add_argument("--client-program", type=Path,
                        help="Exercise the actual packaged call-diarize launcher instead of the source function")
    parser.add_argument("--proxy-program", type=Path,
                        help="Exercise the real demand-loaded llama-swap route on a private test port")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prompt", default="")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    call = args.output_dir / "call"
    call.mkdir()
    shutil.copy2(args.audio, call / "mix.wav")
    with wave.open(str(args.audio), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    revision = "test-binary-sha256:" + sha256(args.binary)
    argv = [str(args.binary), "serve", "asr", "--model", str(args.model),
            "--context", "73728", "--served-model-name", "nemotron-3.5-transcribe",
            "--host", "127.0.0.1", "--port", str(port),
            "--max-request-bytes", "536870912"]
    receipt = {"argv": argv, "binary_sha256": sha256(args.binary),
               "audio_sha256": sha256(args.audio), "prompt": args.prompt,
               "configured_revision": revision, "duration": duration}
    server_env = None
    ready_url = f"http://127.0.0.1:{port}/ready"
    if args.proxy_program:
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            backend_port = available.getsockname()[1]
        backend_argv = argv.copy()
        backend_argv[backend_argv.index("--port") + 1] = "${PORT}"
        # Quote fixed argv safely, while leaving only the native allocated port
        # placeholder unquoted for llama-swap's own command substitution.
        command = " ".join("${PORT}" if part == "${PORT}" else shlex.quote(part)
                           for part in backend_argv)
        config = {"healthCheckTimeout": 180, "logToStdout": "both", "captureBuffer": 0,
                  "startPort": backend_port,
                  "performance": {"disabled": True}, "models": {
                      "nemotron-3.5-transcribe": {"cmd": command, "checkEndpoint": "/ready",
                          "ttl": 120, "timeouts": {"responseHeader": 3600}}}}
        config_path = args.output_dir / "proxy.json"
        config_path.write_text(json.dumps(config, indent=2) + "\n")
        proxy_tmp = args.output_dir / "proxy-tmp"
        proxy_tmp.mkdir()
        server_env = {**os.environ, "TMPDIR": str(proxy_tmp)}
        argv = [str(args.proxy_program), "-config", str(config_path),
                "-listen", f"127.0.0.1:{port}"]
        receipt.update(proxy_argv=argv, proxy_sha256=sha256(args.proxy_program.resolve()),
                       transport="native llama-swap demand route; no model rewrite",
                       ready_scope="proxy HTTP health; model load is included in http_seconds")
        ready_url = f"http://127.0.0.1:{port}/health"
    sys.path.insert(0, str(args.call_package))
    from call_diarize.gufo import execute
    started = time.monotonic()
    with (args.output_dir / "server.stdout.log").open("xb") as out, (
            args.output_dir / "server.stderr.log").open("xb") as err:
        server = subprocess.Popen(argv, stdout=out, stderr=err, env=server_env)
        try:
            deadline = started + 180
            while True:
                if server.poll() is not None:
                    raise RuntimeError(f"owned Gufo server exited {server.returncode}")
                try:
                    with urllib.request.urlopen(ready_url, timeout=1) as response:
                        if response.status == 200:
                            break
                except (OSError, urllib.error.HTTPError):
                    pass
                if time.monotonic() > deadline:
                    raise TimeoutError("owned Gufo server did not become ready in 180 seconds")
                time.sleep(0.2)
            receipt["ready_seconds"] = time.monotonic() - started
            options = SimpleNamespace(call_dir=call, asr_timeout=3600,
                asr_max_tokens=None, gufo_output_dir=None, gufo_publish=True,
                asr_endpoint=f"http://127.0.0.1:{port}",
                asr_model="nemotron-3.5-transcribe", asr_revision=revision, force=False)
            if args.client_program:
                # The packaged defaults must choose Gufo, its pinned revision
                # and canonical publication. Override only this test endpoint.
                client_argv = [str(args.client_program), str(call),
                               "--asr-endpoint", options.asr_endpoint]
                if args.prompt:
                    client_argv += ["--hotwords", args.prompt]
                receipt["client_argv"] = client_argv
                receipt["client_sha256"] = sha256(args.client_program.resolve())
                receipt["producer_exit_code"] = subprocess.run(client_argv, check=False).returncode
                if receipt["producer_exit_code"]:
                    raise RuntimeError(f"packaged producer exited {receipt['producer_exit_code']}")
            else:
                receipt["producer_exit_code"] = execute(options, args.prompt)
            cached = json.loads((call / "asr-raw-gufo/mix.response.json").read_text())
            value = cached["response"]
            manifest = json.loads((call / "asr-raw-gufo/manifest.json").read_text())
            receipt["qualified"] = manifest["qualified"]
            receipt["http_seconds"] = cached["http"]["wall_seconds"]
            receipt["prompt"] = cached["http"]["prompt"]
            receipt["configured_revision"] = cached["request"]["configured_revision"]
            if args.proxy_program:
                receipt["proxy_temp_files_after_request"] = [str(p.relative_to(proxy_tmp))
                    for p in proxy_tmp.rglob("*") if p.is_file()]
            result = {"schema_version": 1, "fixture_id": args.fixture_id,
                "model": "gufo-http:nemotron-3.5-transcribe:IQ4_NL/F16",
                "timing_kind": value["segment_timestamp_source"],
                "word_timing_kind": value["word_timestamp_source"],
                "status": "partial" if value.get("incomplete") else "complete",
                "produces_text": True, "audio_duration": duration, "covered_until": duration,
                "segments": value["segments"],
                "words": [{"start": w["start"], "end": w["end"],
                           "speaker": w["speaker"], "text": w["word"]} for w in value["words"]],
                "runtime": {**receipt, "inference_provenance": value.get("inference_provenance"),
                            "native_timings": value.get("timings")}}
            (args.output_dir / "result.json").write_text(json.dumps(result, indent=2) + "\n")
            if not manifest["qualified"] or receipt["producer_exit_code"] != 0:
                raise RuntimeError("actual post-call producer did not qualify the response")
        except BaseException as error:
            receipt["error"] = {"type": type(error).__name__, "message": str(error)}
            raise
        finally:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=15)
            receipt["server_exit_code"] = server.returncode
            receipt["total_seconds"] = time.monotonic() - started
            (args.output_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(args.output_dir / "result.json")


if __name__ == "__main__":
    main()
