#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reject valid-looking sidecars whose ordering differs from the trained head.

Needs only a vocabulary GGUF carrying the converter's trained code metadata.
Run the probe on compute through runtime-test; neither weights nor a GPU are
loaded. The same guard is called by the native member before model upload.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--probe", type=Path, required=True)
p.add_argument("--model", type=Path, required=True)
p.add_argument("--config", type=Path, required=True)
p.add_argument("--output", type=Path, required=True)
a = p.parse_args()
config = json.loads(a.config.read_text())
reversed_codes = dict(config, codes=list(reversed(config["codes"])),
                      token_ids=list(reversed(config["token_ids"])))
wrong_ids = copy.deepcopy(config)
wrong_ids["token_ids"][0], wrong_ids["token_ids"][1] = (
    wrong_ids["token_ids"][1], wrong_ids["token_ids"][0])
cases = [("pinned", config, True), ("permuted-codes-and-ids", reversed_codes, False),
         ("permuted-ids-only", wrong_ids, False),
         ("different-marker", dict(config, marker="<custom>"), False),
         ("missing-marker", {k: v for k, v in config.items() if k != "marker"}, False),
         ("missing-code", dict(config, codes=config["codes"][:-1]), False)]
results = []
with tempfile.TemporaryDirectory(prefix="reax-sidecar-check-") as temporary:
    root = Path(temporary)
    for name, candidate, expected in cases:
        path = root / (name + ".json")
        path.write_text(json.dumps(candidate))
        completed = subprocess.run([str(a.probe.resolve()), str(a.model), str(path)],
                                   capture_output=True, text=True, check=False)
        observed = json.loads(completed.stdout)
        if observed.get("gpu_used") is not False or observed.get("accepted") is not expected:
            raise AssertionError((name, completed.returncode, observed))
        if completed.returncode != (0 if expected else 2):
            raise AssertionError((name, completed.returncode, completed.stderr))
        results.append({"case": name, "expected_accepted": expected, **observed})
report = {"gpu_used": False, "model_inference_performed": False, "all_passed": True,
          "cases": results, "probe": str(a.probe.resolve()),
          "model": str(a.model), "model_bytes": a.model.stat().st_size,
          "decision_config_sha256": hashlib.sha256(a.config.read_bytes()).hexdigest()}
with a.output.open("x") as output:
    json.dump(report, output, indent=2)
    output.write("\n")
print(json.dumps({"cases": len(results), "all_passed": True, "gpu_used": False}))
