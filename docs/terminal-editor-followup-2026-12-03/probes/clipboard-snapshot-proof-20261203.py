import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

root = Path(tempfile.mkdtemp(prefix="clipboard-snapshot-proof-20261203-", dir="/tmp"))
binary = root / "cliphist"
shutil.copyfile("/tmp/clipboard-sync-proof-20261203-_k62uc_n/cliphist", binary)
binary.chmod(0o700)
db = root / "client" / "history.db"
env = dict(os.environ, XDG_CONFIG_HOME=str(root / "config"), CLIPHIST_CONFIG_PATH=str(root / "isolated.conf"), CLIPHIST_DB_PATH=str(db), CLIPHIST_MAX_ITEMS="64")
env.pop("CLIPBOARD_STATE", None)
os.umask(0o077)

def run(args, data=b"", source=None):
    e = dict(env)
    if source:
        e["CLIPHIST_DB_PATH"] = str(source)
    return subprocess.run([str(binary)] + args, input=data, capture_output=True, env=e, check=True)

payload = bytes(range(256)) * (4*1024*1024//256)
run(["store"], payload)
metrics = {}
snapshot = root / "snapshot.db"
started = time.monotonic()
with db.open("rb") as source:
    fcntl.flock(source.fileno(), fcntl.LOCK_SH)
    locked = time.monotonic()
    with (root / "snapshot.tmp").open("xb") as out:
        shutil.copyfileobj(source, out, length=64*1024)
        out.flush()
        os.fsync(out.fileno())
    os.replace(root / "snapshot.tmp", snapshot)
    fcntl.flock(source.fileno(), fcntl.LOCK_UN)
metrics["snapshot_lock_ms"] = round((time.monotonic()-locked)*1000,3)
metrics["snapshot_total_ms"] = round((time.monotonic()-started)*1000,3)
assert run(["decode", "1"], source=snapshot).stdout == payload
metrics["snapshot_bytes"] = snapshot.stat().st_size

# Expose the cross-process lock contract and the dangerous >1s case using only
# synthetic databases in this private runtime. No clipboard access occurs.
for delay in (0.15, 1.25):
    with db.open("rb") as source:
        fcntl.flock(source.fileno(), fcntl.LOCK_SH)
        started = time.monotonic()
        child = subprocess.Popen([str(binary), "store"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        child.stdin.write(("synthetic-after-lock-"+str(delay)).encode())
        child.stdin.close()
        time.sleep(delay)
        fcntl.flock(source.fileno(), fcntl.LOCK_UN)
    child.wait()
    elapsed = (time.monotonic()-started)*1000
    error = child.stderr.read().decode().strip()
    if delay < 1:
        assert child.returncode == 0, error
    else:
        assert child.returncode != 0 and "timeout" in error, error
    metrics[f"held_{delay}s"] = {"rc":child.returncode,"elapsed_ms":round(elapsed,3),"expected_error":error}

# Snapshot is a separate, read-only view, unaffected by later client stores.
assert len(run(["list"], source=snapshot).stdout.splitlines()) == 1
assert len(run(["list"]).stdout.splitlines()) == 2
report = {"host":os.uname().nodename,"runtime_isolated":True,"synthetic_only":True,"all_assertions_passed":True,"snapshot_sha256":hashlib.sha256(snapshot.read_bytes()).hexdigest(),"metrics":metrics,"remote_workdir":str(root),"scope":"filesystem read-lock/copy proof, not a deployed backup service or network test"}
(root / "result.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
