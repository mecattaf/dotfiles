#!/usr/bin/env python3
"""Export the standalone REAX extension repository from a git commit.

usage: export_release.py <commit> <out-dir> [--holder NAME]

Reads tracked files of one commit only (never the working tree), maps them to the
registry layout and writes a deterministic tree: sorted, fixed modes, every mtime
the commit time, no __pycache__. <out-dir> must not exist or must be empty.
Prints a tree digest so two runs can be compared.
"""
import argparse
import collections
import hashlib
import os
import subprocess
import sys

PKG = "pkgs/gufo-extensions/reax"

# Tracked paths (relative to PKG) that are copied as they are.
COPY_PREFIXES = ("src/", "cmake/", "tests/", "LICENSES/", "docs/")
COPY_FILES = {"extension.cmake", "NOTICE", "models.lock.json"}
# Never shipped: development material, preparation, raw evidence, the release tooling itself.
OMIT_PREFIXES = ("src/dev/", "tests/__pycache__/", "release/", "preparation/", "evidence/", "tools/")
OMIT_FILES = {"cmake/dev.cmake", "tests/cpu_unit_checks.sh", "docs/FLEET.md"}
# Release overlay: file under release/ -> path in the export.
OVERLAY = {
    "README.md": "README.md",
    "THIRD_PARTY_NOTICES.md": "THIRD_PARTY_NOTICES.md",
    "extension.json": "extension.json",
    "docs/QUALITY.md": "docs/QUALITY.md",
    "docs/MODEL-CONTRACTS.md": "docs/MODEL-CONTRACTS.md",
    "docs/QUANTIZATION.md": "docs/QUANTIZATION.md",
    "docs/RELEASING.md": "docs/RELEASING.md",
    "LICENSES/README.txt": "LICENSES/README.txt",
}
# Tracked file elsewhere in the package -> export path (none today).
RELOCATE = {}  # nothing is relocated; the release writes its own docs under release/docs/
LICENSE_TEMPLATE = "release/LICENSE.in"
EXTENSION_CMAKE_TAIL = "release/extension-tail.cmake"


def git(*args, binary=False):
    out = subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout
    return out if binary else out.decode()


def skip(rel):
    parts = rel.split("/")
    return "__pycache__" in parts or rel.endswith((".pyc", ".pyo"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("commit")
    ap.add_argument("out")
    ap.add_argument("--holder", help="copyright holder for LICENSE (default: most frequent commit author)")
    args = ap.parse_args()

    commit = git("rev-parse", "--verify", args.commit + "^{commit}").strip()
    when = int(git("show", "-s", "--format=%ct", commit).strip())
    if os.path.exists(args.out) and os.listdir(args.out):
        sys.exit(f"{args.out} exists and is not empty")

    entries = {}
    listing = git("ls-tree", "-r", "-z", commit, "--", PKG + "/", binary=True)
    for rec in listing.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, kind, sha = meta.decode().split()
        if kind != "blob" or mode == "120000":  # no symlinks in the release
            continue
        entries[path.decode()[len(PKG) + 1:]] = (mode, sha)

    files = {}  # export path -> (mode, bytes)

    def blob(rel):
        mode, sha = entries[rel]
        return ("755" if mode == "100755" else "644"), git("cat-file", "blob", sha, binary=True)

    for rel in sorted(entries):
        if skip(rel) or rel in OMIT_FILES or rel.startswith(OMIT_PREFIXES):
            continue
        if rel in RELOCATE:
            files[RELOCATE[rel]] = blob(rel)
        elif rel in COPY_FILES or rel.startswith(COPY_PREFIXES):
            files[rel] = blob(rel)
    for src, dst in OVERLAY.items():  # a tracked docs/ file of the package wins over the skeleton
        key = "release/" + src
        if key in entries and dst not in files:
            files[dst] = blob(key)

    if "extension.cmake" in files and EXTENSION_CMAKE_TAIL in entries:
        mode, data = files["extension.cmake"]
        files["extension.cmake"] = (mode, data.rstrip(b"\n") + b"\n\n" + blob(EXTENSION_CMAKE_TAIL)[1])

    if LICENSE_TEMPLATE in entries:
        holder = args.holder
        if not holder:
            names = git("log", "--format=%an", commit, "--", PKG).split("\n")
            counts = collections.Counter(n for n in names if n)
            holder = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        text = blob(LICENSE_TEMPLATE)[1].decode().replace("@HOLDER@", holder)
        files["LICENSE"] = ("644", text.encode())

    digest = hashlib.sha256()
    for rel in sorted(files):
        mode, data = files[rel]
        path = os.path.join(args.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        os.chmod(path, int(mode, 8) & 0o755)
        os.utime(path, (when, when))
        digest.update(f"{rel}\0{mode}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    for dirpath, _, _ in os.walk(args.out):
        os.utime(dirpath, (when, when))
    print(f"commit {commit}")
    print(f"files {len(files)}")
    print(f"tree-digest sha256:{digest.hexdigest()}")


if __name__ == "__main__":
    main()
