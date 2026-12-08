import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile
import time

root=Path(tempfile.mkdtemp(prefix="clipboard-resource-proof-20261203-",dir="/tmp"))
binary=root/"cliphist"
shutil.copyfile("/tmp/clipboard-sync-proof-20261203-_k62uc_n/cliphist",binary)
binary.chmod(0o700)
env=dict(os.environ,XDG_CONFIG_HOME=str(root/"config"),XDG_CACHE_HOME=str(root/"cache"),CLIPHIST_CONFIG_PATH=str(root/"isolated.conf"),CLIPHIST_DB_PATH=str(root/"state"/"history.db"),CLIPHIST_MAX_ITEMS="3")
env.pop("CLIPBOARD_STATE",None)
out=[]
os.umask(0o077)
for name,size in (("text39",39),("binary4MiB",4*1024*1024),("rejected8MiB",8*1024*1024)):
    samples=[]
    inp=root/(name+".input")
    inp.write_bytes((bytes(range(256))*((size+255)//256))[:size])
    for iteration in range(20):
        peaks=[]
        started=time.monotonic()
        with inp.open("rb") as stdin, (root/"stderr").open("wb") as stderr:
            child=subprocess.Popen([str(binary),"store"],stdin=stdin,stdout=subprocess.DEVNULL,stderr=stderr,env=env)
            proc=Path("/proc")/str(child.pid)
            while child.poll() is None:
                try:
                    # Ignore Python's pre-exec address space. The executable's
                    # own proc memory counters are measured after exec only.
                    if (proc/"comm").read_text().strip()=="cliphist":
                        fields=dict(line.split(":",1) for line in (proc/"status").read_text().splitlines() if ":" in line)
                        if "VmHWM" in fields:
                            peaks.append(int(fields["VmHWM"].split()[0]))
                except (FileNotFoundError,ProcessLookupError):
                    pass
                time.sleep(0.00025)
        assert child.returncode==0,(name,(root/"stderr").read_text())
        samples.append({"ms":round((time.monotonic()-started)*1000,3),"hwm_kib":max(peaks) if peaks else None,"samples":len(peaks)})
    times=sorted(x["ms"] for x in samples)
    peaks=[x["hwm_kib"] for x in samples if x["hwm_kib"] is not None]
    out.append({"case":name,"bytes":size,"runs":len(samples),"elapsed_p50_ms":round(statistics.median(times),3),"elapsed_p95_ms":times[18],"post_exec_hwm_min_kib":min(peaks),"post_exec_hwm_max_kib":max(peaks),"runs_with_memory_sample":len(peaks),"raw":samples})
report={"host":os.uname().nodename,"runtime_isolated":True,"synthetic_only":True,"method":"/proc/<pid>/status VmHWM sampled every250us after comm becomes cliphist; elapsed includes observer overhead; HWM observation may miss a final short peak; no live Wayland clipboard","cases":out,"remote_workdir":str(root)}
(root/"result.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps({**report,"cases":[{k:v for k,v in c.items() if k!="raw"} for c in out]},indent=2))
