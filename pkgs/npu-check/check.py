"""Is the Intel NPU usable from OpenVINO? One PASS/FAIL line per layer.

Layers: kernel driver, firmware, device node, Level Zero driver discovery,
OpenVINO's device list, the NPU's properties, then one static-shape model built
in memory and run on CPU, GPU and NPU. The NPU run must move
npu_busy_time_us, the kernel's own account of time the NPU spent on jobs.

Exit status: 0 all pass; 1 an NPU layer failed; 2 only a CPU or GPU baseline
failed. -v also prints every property the NPU plugin reports, as upstream's
hello_query_device sample does (nixpkgs builds OpenVINO without samples).
"""

import argparse
import os
import stat
import statistics
import subprocess
import sys
import time
from pathlib import Path

SYSFS = Path("/sys/class/accel")
NODES = Path("/dev/accel")
DRIVER = "libze_intel_npu.so.1"
SIZE = 256
RUNS = 20

failed = set()


def report(ok, layer, detail, kind="npu"):
    if ok is False:
        failed.add(kind)
    status = {True: "PASS", False: "FAIL", None: "SKIP"}[ok]
    print(f"{status} {layer}: {detail}", flush=True)
    return ok


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return "?"


def find_npu():
    for accel in sorted(SYSFS.glob("accel*")):
        if (accel / "device/driver").resolve().name == "intel_vpu":
            return accel
    return None


def kernel(accel):
    if accel is None:
        return report(False, "kernel", f"no {SYSFS} device is bound to intel_vpu")
    device = accel / "device"
    ids = f"{read(device / 'vendor')}:{read(device / 'device')}"
    report(
        True,
        "kernel",
        f"intel_vpu bound to {device.resolve().name} ({ids}), scheduler {read(device / 'sched_mode')}",
    )


def firmware():
    # The driver exposes no firmware attribute in sysfs; its probe line is the record.
    try:
        log = subprocess.run(
            ["journalctl", "-k", "-b", "-o", "cat", "--no-pager", "-g", "intel_vpu.*Firmware:"],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        log = ""
    lines = [line for line in log.splitlines() if "Firmware: " in line]
    if not lines:
        return report(None, "firmware", "no intel_vpu firmware line in this boot's kernel log")
    report(True, "firmware", "*".join(lines[-1].split("Firmware: ", 1)[1].split("*")[:2]))


def device_node(accel):
    path = NODES / (accel.name if accel else "accel0")
    try:
        mode = path.stat().st_mode
    except OSError as error:
        return report(False, "device node", f"{path}: {error.strerror}")
    usable = stat.S_ISCHR(mode) and os.access(path, os.R_OK | os.W_OK)
    access = "read-write for this user" if usable else "not read-write for this user (render group?)"
    report(usable, "device node", f"{path} mode {stat.S_IMODE(mode):o}, {access}")


def level_zero():
    # nixpkgs' Level Zero loader enables a driver only if its file exists in
    # LD_LIBRARY_PATH or /run/opengl-driver/lib, then dlopens it by name.
    directories = [d for d in os.environ.get("LD_LIBRARY_PATH", "").split(":") if d]
    for directory in directories + ["/run/opengl-driver/lib"]:
        library = Path(directory) / DRIVER
        if os.access(library, os.R_OK):
            return report(True, "level zero", f"{DRIVER} found, {library.resolve()}")
    report(
        False,
        "level zero",
        f"{DRIVER} is neither in LD_LIBRARY_PATH nor in /run/opengl-driver/lib"
        " (enter the npu dev shell, or activate hosts/client/npu.nix)",
    )


def listed(devices, name):
    return any(device == name or device.startswith(name + ".") for device in devices)


def npu_properties(core, props, npu, verbose):
    supported = core.get_property("NPU", props.supported_properties())
    wanted = [
        props.device.full_name(),
        props.device.architecture(),
        npu.driver_version(),
        npu.compiler_version(),
        npu.device_total_mem_size(),
    ]
    values, errors = {}, []
    for key in supported if verbose else wanted:
        if key not in supported or key == props.supported_properties():
            continue
        try:
            values[key] = core.get_property("NPU", key)
        except Exception as error:  # the driver and its compiler answer these
            values[key] = "unreadable"
            if key in wanted:
                errors.append(f"{key}: {flat(error)}")
    summary = ", ".join(f"{key}={values[key]}" for key in wanted if key in values)
    report(not errors, "npu properties", "; ".join(errors) or summary)
    if verbose:
        for key, value in values.items():
            print(f"     {key}: {value}")


def flat(error):
    return " | ".join(line.strip() for line in str(error).splitlines() if line.strip())[:600]


def busy_time(accel):
    try:
        return int((accel / "device/npu_busy_time_us").read_text())
    except (OSError, ValueError):
        return None


def infer(ov, ops, np, core, devices, device, accel):
    layer, kind = f"infer {device}", "npu" if device == "NPU" else "baseline"
    if not listed(devices, device):
        return report(False, layer, "not listed by OpenVINO", kind)
    x = ops.parameter([1, SIZE, SIZE], np.float32, name="x")
    weights = ops.constant(np.ones((SIZE, SIZE), dtype=np.float32))
    model = ov.Model([ops.relu(ops.matmul(x, weights, False, False))], [x])
    data = np.ones((1, SIZE, SIZE), dtype=np.float32)
    try:
        start = time.perf_counter()
        compiled = core.compile_model(model, device)
        compile_s = time.perf_counter() - start
        before = busy_time(accel) if accel else None
        times = []
        for _ in range(RUNS):
            start = time.perf_counter()
            result = compiled(data)[0]
            times.append(time.perf_counter() - start)
        after = busy_time(accel) if accel else None
    except Exception as error:
        return report(False, layer, flat(error), kind)
    detail = f"{RUNS} runs, median {statistics.median(times) * 1e3:.2f} ms, compile {compile_s:.2f} s"
    correct = bool(np.allclose(result, SIZE))
    if not correct:
        detail += f", wrong output (expected {SIZE}, got {float(np.ravel(result)[0])})"
    if device != "NPU":
        return report(correct, layer, detail, kind)
    if before is None or after is None:
        return report(False, layer, detail + ", npu_busy_time_us unreadable")
    report(correct and after > before, layer, detail + f", npu_busy_time_us +{after - before}")


def main():
    parser = argparse.ArgumentParser(
        prog="npu-check", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="print every NPU property")
    args = parser.parse_args()

    accel = find_npu()
    kernel(accel)
    firmware()
    device_node(accel)
    level_zero()
    try:
        import numpy as np
        import openvino as ov
        import openvino.opset13 as ops
        import openvino.properties as props
        import openvino.properties.intel_npu as npu

        core = ov.Core()
        devices = core.available_devices
    except Exception as error:
        report(False, "openvino", flat(error))
        return 1
    # What the loader really opened, not what the search above predicts.
    loaded = {line.split()[-1] for line in Path("/proc/self/maps").read_text().splitlines() if DRIVER[:-2] in line}
    driver = f"NPU driver {', '.join(sorted(loaded))}" if loaded else "no NPU driver loaded"
    has_npu = listed(devices, "NPU")
    report(has_npu, "openvino", f"{ov.__version__} lists {', '.join(devices) or 'no device'}; {driver}")
    if has_npu:
        try:
            npu_properties(core, props, npu, args.verbose)
        except Exception as error:
            report(False, "npu properties", flat(error))
    else:
        report(False, "npu properties", "no NPU device")
    for device in ("CPU", "GPU", "NPU"):
        infer(ov, ops, np, core, devices, device, accel)
    return 1 if "npu" in failed else 2 if "baseline" in failed else 0


if __name__ == "__main__":
    sys.exit(main())
