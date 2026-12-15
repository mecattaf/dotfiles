#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Copy evidence JSON into docs/artifacts with host paths, host names and profile ids scrubbed.

usage: sanitize_artifacts.py <out-dir> <label>=<source-file> ...
Text-level replacement (the JSON structure is kept, and is re-parsed to prove it is still JSON).
The output must pass release/lint_release.py (HOSTPATH, HOSTNAME, PROFILEID rules).
"""
import json
import re
import sys
from pathlib import Path

RULES = [
    (r"/nix/store/[a-z0-9]{32}-([^/\s\"]+)", r"<store>/\1"),
    (r"/nix/store\b", "<store>"),
    (r"/home/[A-Za-z0-9_.-]+/[^\s\"',)\\]*", "<home-path>"),
    (r"/(?:tmp|mnt|var/tmp)/[^\s\"',)\\]*", "<host-path>"),
    (r"\b(strix-coordinator|strix-worker)\b", "<compute-host>"),
    (r"\bllama-swap\b", "<model-server>"),
    (r"\b(fleet-exec|runtime-test|herdr)\b", "<tool>"),
    (r"\b(nas|tom|mecattaf|thomas|dotfiles|rawa-care)\b", "<redacted>"),
    (r"reax14-(?:component|native)[\w-]*|manifest:reax14[\w-]*", "<profile-id>"),
    (r"component-(?:utopia|karpo|d3u)[\w.-]*", "<profile-id>"),
    (r"\b(?:local|native)-(?:reference|ud-q8|d3-q8)\b", "<profile-id>"),
]


def scrub(text):
    for pat, rep in RULES:
        text = re.sub(pat, rep, text, flags=re.I if pat.startswith(r"\b(nas") else 0)
    return text


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for spec in sys.argv[2:]:
        label, src = spec.split("=", 1)
        text = scrub(Path(src).read_text())
        json.loads(text)
        (out / f"{label}.json").write_text(text if text.endswith("\n") else text + "\n")
        print(f"{label}.json <- {Path(src).name}")


if __name__ == "__main__":
    main()
