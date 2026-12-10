#!/usr/bin/env python3
"""O1 CPU construction checks: every profile builds its runner and exits 0 on
empty JSONL; artifact guards refuse mismatched precision; component planning
refusals answer per request. Run under runtime-test WITHOUT GPU devices."""
import json, os, subprocess, sys, time
from pathlib import Path

GUFO = "/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo"
EXT = "/tmp/reax-gpu-qualification/ext"
P = Path("/tmp/reax-gpu-qualification/profiles")
O1 = Path("/tmp/reax-gpu-qualification/o1")
G = O1 / "guard-profiles"
G.mkdir(exist_ok=True)
REV = "5fe7ccea482bc7d63c65296eae1df5763ce04564"
NFS_D3 = "/mnt/library/weights/reax-d3u-native-reference/d3-ultra-BF16-f32readout.gguf"
D3Q8 = "/mnt/library/weights/reax-d3u-native-q8-candidate/d3-ultra-Q8_0-conservative-f32readout.gguf"
UQ8 = "/mnt/library/weights/reax-utopia-native-q8-candidate/utopia-Q8_0-f32readout.gguf"
UBF = "/tmp/reax-model-prep/utopia-BF16-f32readout.gguf"
UCFG = str(P / "part-utopia/decision_config.json")
KCFG = str(P / "part-karpo/decision_config.json")
KBF = "/tmp/reax-model-prep/karpo-NVFP4-dequant-BF16-f32readout.gguf"

def component(name, precision, part, art):
    path = G / name
    path.write_text(json.dumps({"schema": "reax14-native-component-v1", "release_revision": REV,
                                "precision": precision, "parts": {part: art}}, indent=2) + "\n")
    return path

def run(profile, stdin="", context=8192):
    env = {k: v for k, v in os.environ.items() if k not in ("GUFO_SDK_DIR", "REAX_TRACE_DIR")}
    env["GUFO_EXTENSIONS_DIR"] = EXT
    argv = [GUFO, "decide", "--model", str(profile), "--context", str(context), "--jsonl"]
    start = time.monotonic()
    proc = subprocess.run(argv, input=stdin, text=True, capture_output=True, env=env, timeout=900)
    return {"argv": argv, "exit_code": proc.returncode, "seconds": round(time.monotonic() - start, 2),
            "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-2000:]}

only = set(sys.argv[1:])
cases = []
def case(label, profile, expect_zero, **kw):
    if only and label not in only:
        return
    r = run(profile, **kw)
    r.update(label=label, profile=str(profile), expected_exit_zero=expect_zero,
             passed=(r["exit_code"] == 0) == expect_zero)
    try:
        r["profile_json"] = json.loads(Path(profile).read_text())
    except Exception:
        pass
    cases.append(r)
    print(f"{label}: exit {r['exit_code']} in {r['seconds']} s -> {'PASS' if r['passed'] else 'FAIL'}", flush=True)

for name in ["local-reference.json", "local-d3-q8.json", "local-ud-q8.json",
             "component-utopia-reference.json", "component-karpo-reference.json",
             "component-d3u-reference.json", "component-utopia-q8.json", "component-d3u-q8.json"]:
    case("construct:" + name, P / name, True)
# d3u reference over NFS while the local copy is still being staged by S1.
case("construct:component-d3u-reference-nfs",
     component("d3u-reference-nfs.json", "sequential-16bit-reference", "d3u", {"weights": NFS_D3}), True)
# Reference/Q8 guards (artifact precision validated at construction).
case("guard:d3u-reference-on-q8", component("d3u-ref-on-q8.json", "sequential-16bit-reference", "d3u", {"weights": D3Q8}), False)
case("guard:d3u-q8-on-bf16", component("d3u-q8-on-bf16.json", "sequential-d3-q8_0-candidate", "d3u", {"weights": NFS_D3}), False)
case("guard:utopia-reference-on-q8", component("u-ref-on-q8.json", "sequential-16bit-reference", "utopia", {"weights": UQ8, "decision_config": UCFG}), False)
case("guard:utopia-q8-on-bf16", component("u-q8-on-bf16.json", "sequential-ud-q8_0-candidate", "utopia", {"weights": UBF, "decision_config": UCFG}), False)
case("guard:karpo-under-d3-q8", component("k-d3q8.json", "sequential-d3-q8_0-candidate", "karpo", {"weights": KBF, "decision_config": KCFG}), False)
case("guard:utopia-under-d3-q8", component("u-d3q8.json", "sequential-d3-q8_0-candidate", "utopia", {"weights": UBF, "decision_config": UCFG}), False)
ens = json.loads((P / "local-reference.json").read_text())
ens["parts"]["d3u"] = {"weights": D3Q8}
(G / "ensemble-ref-on-d3q8.json").write_text(json.dumps(ens, indent=2) + "\n")
case("guard:ensemble-reference-on-d3-q8", G / "ensemble-ref-on-d3q8.json", False)
# Component planning refusals answer per request and the session continues
# (no Run, no GPU): unknown question type, then a request longer than --context.
refusals = (json.dumps({"state": "x", "questions": {"q": {"type": "bogus"}}}) + "\n" +
            json.dumps({"state": "word " * 400, "questions": {"q": {"type": "noul"}}}) + "\n")
for label, profile in [("refusal:d3u", G / "d3u-reference-nfs.json"),
                       ("refusal:karpo", P / "component-karpo-reference.json")]:
    if only and label not in only:
        continue
    r = run(profile, stdin=refusals, context=64)
    lines = [json.loads(l) for l in r["stdout"].splitlines() if l.strip()]
    ok = (r["exit_code"] == 0 and len(lines) == 2 and all("error" in l and "answers" not in l for l in lines))
    r.update(label=label, profile=str(profile), responses=lines, passed=ok, expected_exit_zero=True)
    cases.append(r)
    print(f"{label}: exit {r['exit_code']}, {len(lines)} responses -> {'PASS' if ok else 'FAIL'}", flush=True)
out = O1 / "logs" / ("cpu-construction.json" if not only else "cpu-construction-partial.json")
out.write_text(json.dumps({"gpu_used": False, "runtime_isolation": "target runtime-test without GPU devices",
                           "binary": GUFO, "extensions_dir": EXT, "cases": cases,
                           "all_passed": all(c["passed"] for c in cases)}, indent=1) + "\n")
print("all_passed", all(c["passed"] for c in cases), "->", out)
