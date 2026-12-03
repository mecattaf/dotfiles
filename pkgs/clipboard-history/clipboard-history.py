"""Remember pending capture, then let SQLite and systemd own delivery."""

import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def claim_lock(directory):
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    with (directory / "capture.lock").open("a+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield stream


def mark_pending(directory):
    with (directory / "pending").open("wb") as stream:
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(directory)


def store(config):
    # Clearing the *current* selection is not a request to erase durable history.
    # Keep upstream's sensitive/empty exclusions, without mirroring a new clear
    # interpretation into the NAS archive if wl-clipboard gains that state.
    if os.environ.get("CLIPBOARD_STATE") in {"nil", "clear", "sensitive"}:
        return 0
    database = Path(config["database"])
    directory = database.parent
    with claim_lock(directory) as lock:
        already_pending = (directory / "pending").exists() or (directory / "claimed").exists()
        # Mark before the commit, under the same short lock the sync worker
        # uses to claim it. Network I/O never runs under this lock.
        mark_pending(directory)
        # Keep the actual writer in the lock lifetime if this parent is killed
        # while Clipvault is still reading input or committing its transaction.
        result = subprocess.run([
            config["clipvault"], "--database", str(database), "store",
            "--max-entries", "0", "--max-entry-age", "0s",
            "--max-entry-length", str(config["maxEntryBytes"]),
        ], check=False, pass_fds=(lock.fileno(),))
        if result.returncode == 0 and not database.exists() and not already_pending:
            # Native exclusions (empty/whitespace/oversize) can return before
            # creating a first database. They did not commit any history. Do
            # not turn that first ignored copy into an endless missing-origin
            # retry, and do not clear older interrupted work in this case.
            (directory / "pending").unlink()
            sync_directory(directory)
    return result.returncode


def replicate_once(config, replication_lock):
    database = Path(config["database"])
    directory = database.parent
    pending = directory / "pending"
    claimed = directory / "claimed"
    with claim_lock(directory):
        if not database.is_file():
            if pending.exists() or claimed.exists():
                # Preserve the last NAS replica; never create an empty origin
                # merely to get a successful replication exit status.
                raise FileNotFoundError(f"pending history has no origin: {database}")
            return 0
        if pending.exists():
            os.replace(pending, claimed)
        elif not claimed.exists():
            # Unconditional startup/manual catch-up also covers marker loss.
            with claimed.open("wb") as stream:
                os.fsync(stream.fileno())
        sync_directory(directory)
    result = subprocess.run([
        config["sqliteRsync"], str(database), config["replica"],
        "--exe", config["remoteExecutable"], "--ssh", config["ssh"],
    ], check=False, pass_fds=(replication_lock.fileno(),))
    if result.returncode:
        return result.returncode
    with claim_lock(directory):
        claimed.unlink()
        sync_directory(directory)
        # A newer pending marker is intentionally untouched. The native path
        # unit rechecks it when this worker becomes inactive, closing the
        # last-copy/worker-exit race without a custom scheduler.
    return 0


def replicate(config):
    directory = Path(config["database"]).parent
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    # systemd serializes ordinary jobs. Also serialize an explicit manual
    # invocation so the replica never has two writers. Capture uses a different
    # lock and never waits on the network.
    with (directory / "replication.lock").open("a+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        return replicate_once(config, stream)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("operation", choices=("store", "sync"))
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    try:
        return store(config) if args.operation == "store" else replicate(config)
    except (OSError, ValueError) as error:
        print(f"clipboard-history: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
