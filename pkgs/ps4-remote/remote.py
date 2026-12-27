"""One physical CUH-1003A. Sony leases an address, Linux uses a static NFS root."""

import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid


def sony_address(leases, mac, cfg, now):
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
        raise ValueError("Expected the console's wired MAC in lowercase")
    matches = []
    subnet = ipaddress.IPv4Network(cfg["subnet"])
    for line in leases.splitlines():
        fields = line.split()
        if len(fields) < 3 or fields[1].lower() != mac:
            continue
        expiry = int(fields[0])
        if expiry and expiry <= now:
            continue
        addr = ipaddress.IPv4Address(fields[2])
        if addr not in subnet or addr in (subnet.network_address, subnet.broadcast_address):
            raise ValueError("Unexpected Sony lease outside the usable LAN range")
        if str(addr) in (cfg["ps4Linux"], cfg["nas"]):
            raise ValueError("Conflicting Sony and infrastructure addresses")
        matches.append(str(addr))
    if len(matches) != 1:
        raise ValueError("Need one current wired lease for this console")
    return matches[0]


def sony(cfg, wait=False):
    mac = (Path.home() / ".config/ps4-remote/wired-mac").read_text().strip()
    leases = Path("/var/lib/dnsmasq/dnsmasq.leases").read_text()
    address = sony_address(leases, mac, cfg, time.time())
    # A lease can outlive a power-off or be reassigned.
    deadline = 180 if wait else 2
    subprocess.run(["ping", "-n", "-c", "1", "-w", str(deadline), "-I", "enp1s0", address],
                   check=True, stdout=subprocess.DEVNULL, timeout=deadline + 3)
    neighbors = json.loads(subprocess.check_output(
        ["ip", "-j", "neigh", "show", "to", address, "dev", "enp1s0"], timeout=3))
    if len(neighbors) != 1 or neighbors[0].get("lladdr") != mac:
        raise ValueError("The live wired neighbor does not match the console")
    return address


# Run the identity and systemd checks together on the pinned SSH connection.
CHECK = r"""
set -eu
test "$(hostname)" = ps4-dummy
test "$(uname -r)" = 6.15.4-crashnt-2
test "$(cat /sys/class/net/eth0/device/vendor)" = 0x104d
test "$(cat /sys/class/net/eth0/device/device)" = 0x909e
test "$(findmnt -rn -o SOURCE /)" = "$1"
test "$(findmnt -rn -o FSTYPE /)" = nfs
grep -Eq '^ID=(nixos|"nixos")$' /etc/os-release
systemctl is-system-running --wait --quiet
systemctl is-active --quiet multi-user.target
boot=$(cat /proc/sys/kernel/random/boot_id)
test -n "$boot"
if [ "$2" != check ]; then
    hash=$(printf '%s' "$boot" | sha256sum)
    test "${hash%% *}" = "$2"
    sudo -n systemctl poweroff
fi
printf '%s\n' "$boot"
"""


def digest(value):
    parsed = uuid.UUID(value)
    if value != str(parsed) or parsed.version != 4:
        raise ValueError("Invalid kernel boot UUID")
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def linux(cfg, previous=None, poweroff=None):
    cmd = ["ssh", "-T"]
    for option in ("BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
                   "ConnectTimeout=5", "ForwardAgent=no", "ClearAllForwardings=yes",
                   "ControlMaster=no", "ControlPath=none",
                   "ConnectionAttempts=180" if previous else "ConnectionAttempts=1"):
        cmd += ["-o", option]
    source = cfg["nas"] + ":" + cfg["rootPath"]
    action = boot_token(poweroff) if poweroff is not None else "check"
    cmd += ["tom@" + cfg["ps4Linux"], "sh", "-se", "--", source, action]
    result = subprocess.run(cmd, input=CHECK, text=True, stdout=subprocess.PIPE,
                            timeout=300 if previous else 15, check=True)
    current = digest(result.stdout.strip())
    if previous == current:
        raise ValueError("Still the previous Linux boot")
    return current


def boot_token(value):
    if not re.fullmatch("[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("Use the digest printed by status")
    return value


def main(args, cfg):
    parser = argparse.ArgumentParser(prog="ps4-remote", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("sony", help="check the current wired Sony lease and live neighbor")
    commands.add_parser("wait-sony", help="wait up to 180 seconds for the current lease to answer")
    commands.add_parser("poweroff", help="request normal shutdown of this specific Linux boot").add_argument(
        "current", type=boot_token)
    commands.add_parser("status", help="verify the current Linux boot and print its digest")
    commands.add_parser("wait-linux", help="wait for a different verified boot").add_argument(
        "previous", type=boot_token)
    options = parser.parse_args(args)
    if os.uname().nodename != "nas":
        raise ValueError("Run ps4-remote on the NAS")
    if options.action in ("sony", "wait-sony"):
        print(sony(cfg, wait=options.action == "wait-sony"))
    elif options.action == "poweroff":
        linux(cfg, poweroff=options.current)
        print("Shutdown requested. Keep NFS available until the console is off.")
    else:
        print(linux(cfg, getattr(options, "previous", None)))


if __name__ == "__main__":
    try:
        main(sys.argv[2:], json.loads(Path(sys.argv[1]).read_text()))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"ps4-remote: {error}")
