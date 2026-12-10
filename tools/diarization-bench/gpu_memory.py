#!/usr/bin/env python3
"""Measure locked-device memory counters around one benchmark command.

Counters cover the whole GPU, including any resident allocations. They are
distinct from a framework allocator's peaks and are not process attribution.
Only launch inside the existing GPU lock and runtime-test device allowance.
"""
import argparse
import json
from pathlib import Path
import subprocess
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", type=Path, default=Path("/sys/class/drm/renderD128/device"))
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a command is required after --")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    counters = {name: args.device / name for name in ("mem_info_vram_used", "mem_info_gtt_used")}
    result = {"scope": "system-wide locked GPU; includes resident allocations",
              "device_path": str(args.device), "sample_period_seconds": 0.1,
              "command": command, "baseline_bytes": {}, "peak_bytes": {},
              "sample_count": 0, "read_errors": {}}
    stop = threading.Event()
    started = time.monotonic()

    def sample():
        result["sample_count"] += 1
        for name, path in counters.items():
            try:
                value = int(path.read_text().strip())
                if value < 0:
                    raise ValueError("negative memory counter")
                result["baseline_bytes"].setdefault(name, value)
                result["peak_bytes"][name] = max(result["peak_bytes"].get(name, value), value)
            except (OSError, ValueError) as error:
                result["read_errors"][name] = str(error)

    def monitor():
        while not stop.wait(0.1):
            sample()

    # Reserve the receipt before starting work; existing evidence is untouched.
    with args.output.open("x") as receipt:
        sample()
        thread = threading.Thread(target=monitor, daemon=True)
        thread.start()
        try:
            completed = subprocess.run(command, check=False)
            result["exit_code"] = completed.returncode
        finally:
            stop.set()
            thread.join()
            sample()
            result["wall_seconds"] = time.monotonic() - started
            result["peak_increment_bytes"] = {
                name: value - result["baseline_bytes"][name]
                for name, value in result["peak_bytes"].items()}
            json.dump(result, receipt, indent=2)
            receipt.write("\n")
    raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
