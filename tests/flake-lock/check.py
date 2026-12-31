"""Check a flake lock: no duplicate JSON keys, and held inputs stay where they are.

usage: check.py flake.lock [--held INPUT=REVISION ...]

A held input is one the flake pins by revision on purpose (the kernel). Its
lock node must be locked at that revision, and its recorded URL must name the
same revision, so that no refresh of another input and no `nix flake update`
can move it.

nixpkgs-fresh supplies the packages that should run ahead of the base, so its
lock must not be older than the one of nixpkgs (#939).
"""

import json
from pathlib import Path
import sys


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def check_held(lock, name, revision):
    nodes = lock["nodes"]
    node_name = nodes[lock["root"]]["inputs"].get(name)
    if not isinstance(node_name, str):
        raise ValueError(f"held input {name} is not a direct input with its own lock node")
    node = nodes[node_name]
    locked = node["locked"].get("rev")
    if locked != revision:
        raise ValueError(f"held input {name} is locked at {locked}, expected {revision}")
    original = node["original"].get("rev")
    if original != revision:
        raise ValueError(
            f"held input {name} must be declared by revision {revision}, found {original}"
        )


def check_fresh(lock):
    nodes = lock["nodes"]
    inputs = nodes[lock["root"]]["inputs"]
    fresh, base = (
        nodes[inputs[name]]["locked"]["lastModified"] for name in ("nixpkgs-fresh", "nixpkgs")
    )
    if fresh < base:
        raise ValueError("nixpkgs-fresh is older than nixpkgs: run nix flake update nixpkgs-fresh")


def main(arguments):
    locks = []
    held = []
    arguments = list(arguments)
    while arguments:
        argument = arguments.pop(0)
        if argument == "--held":
            if not arguments or "=" not in arguments[0]:
                sys.exit("--held needs INPUT=REVISION")
            held.append(tuple(arguments.pop(0).split("=", 1)))
        else:
            locks.append(argument)
    for path in locks:
        try:
            lock = json.loads(Path(path).read_text(), object_pairs_hook=unique_object)
            for name, revision in held:
                check_held(lock, name, revision)
            check_fresh(lock)
        except KeyError as error:
            sys.exit(f"{path}: missing lock field {error}")
        except (OSError, ValueError) as error:
            sys.exit(f"{path}: {error}")


main(sys.argv[1:])
