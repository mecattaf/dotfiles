import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import urllib.request

root = Path(tempfile.mkdtemp(prefix="clipboard-sync-proof-20261203-", dir="/tmp"))
binary = root / "cliphist"
url = "https://github.com/sentriz/cliphist/releases/download/v0.7.0/v0.7.0-linux-amd64"
urllib.request.urlretrieve(url, binary)
binary.chmod(0o700)
env = dict(os.environ, XDG_CONFIG_HOME=str(root / "config"), XDG_CACHE_HOME=str(root / "cache"), CLIPHIST_DB_PATH=str(root / "state" / "history.db"), CLIPHIST_MAX_ITEMS="3")
env["CLIPHIST_CONFIG_PATH"] = str(root / "isolated.conf")
env.pop("CLIPBOARD_STATE", None)
metrics = []

def run(name, args, data=b"", extra=None, fail_ok=False):
    input_path = root / "input"
    output_path = root / "output"
    error_path = root / "error"
    input_path.write_bytes(data)
    e = dict(env)
    e.update(extra or {})
    started = time.monotonic()
    with input_path.open("rb") as inp, output_path.open("wb") as out, error_path.open("wb") as err:
        child = subprocess.Popen([str(binary)] + args, stdin=inp, stdout=out, stderr=err, env=e)
        _, status, usage = os.wait4(child.pid, 0)
        child.returncode = os.waitstatus_to_exitcode(status)
    result = output_path.read_bytes()
    error = error_path.read_bytes().decode("utf-8", errors="replace")
    metrics.append({"case": name, "ms": round((time.monotonic()-started)*1000, 3), "peak_rss_kib": usage.ru_maxrss, "rc": child.returncode, "input_bytes": len(data), "output_bytes": len(result)})
    if child.returncode and not fail_ok:
        raise RuntimeError(f"{name}: {error}")
    return result, child.returncode, error

version_result = run("version", ["version"])
version = (version_result[0].decode() + version_result[2]).strip()
text = " \tleading\n雪 and terminal trailing \t\n\n".encode()
run("store-byte-exact-text", ["store"], text)
assert run("decode-byte-exact-text", ["decode", "1"])[0] == text
png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jA1sAAAAASUVORK5CYII=")
run("store-png", ["store"], png)
assert run("decode-byte-exact-png", ["decode", "2"])[0] == png
run("store-sensitive-skipped", ["store"], b"synthetic-private", {"CLIPBOARD_STATE":"sensitive"})
rows = run("list-after-sensitive", ["list"])[0].splitlines()
assert len(rows) == 2
run("store-repeat-text", ["store"], text)
assert len(run("list-after-dedupe", ["list"])[0].splitlines()) == 2
run("store-three", ["store"], b"synthetic-three")
run("store-four", ["store"], b"synthetic-four")
rows = run("list-item-cap", ["list"])[0].splitlines()
assert len(rows) == 3, ("item cap count", len(rows), version)
old = run("decode-evicted-png", ["decode", "2"], fail_ok=True)
assert old[1] != 0
large = bytes(range(256)) * (4*1024*1024 // 256)
run("store-4MiB", ["store"], large)
newest_id = run("list-4MiB-id", ["list"])[0].split(b"\t", 1)[0].decode()
decoded = run("decode-byte-exact-4MiB", ["decode", newest_id])[0]
assert decoded == large
oversized = bytes(range(256)) * (8*1024*1024 // 256)
run("store-8MiB-silently-skipped", ["store"], oversized)
assert run("list-after-oversized", ["list"])[0].split(b"\t", 1)[0].decode() == newest_id
_, badrc, baderr = run("no-native-sync-command", ["sync"], fail_ok=True)
assert badrc != 0
db = Path(env["CLIPHIST_DB_PATH"])
report = {"host":os.uname().nodename, "runtime_isolated":True, "url":url, "binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(), "version":version, "synthetic_only":True, "all_assertions_passed":True, "db_bytes":db.stat().st_size, "db_mode":oct(stat.S_IMODE(db.stat().st_mode)), "parent_dir_mode":oct(stat.S_IMODE(db.parent.stat().st_mode)), "native_sync_error":baderr.strip(), "metrics":metrics, "remote_workdir":str(root)}
(root / "result.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
