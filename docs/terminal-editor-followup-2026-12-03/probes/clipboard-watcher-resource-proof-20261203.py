import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

root=Path(tempfile.mkdtemp(prefix="clipboard-watcher-proof-20261203-",dir="/tmp"))
env=dict(os.environ,WAYLAND_DISPLAY="clipboard-resource-proof",XDG_CONFIG_HOME=str(root/"config"),XDG_CACHE_HOME=str(root/"cache"))
env.pop("DISPLAY",None)
weston="/nix/store/hb5pb8c6xk0f5sjl7vpiv0gypfdg6agg-weston-16.0.0/bin/weston"
log=root/"weston.log"
report={"host":os.uname().nodename,"runtime_isolated":True,"synthetic_only":True,"private_compositor":True,"remote_workdir":str(root)}
watch=None
with (root/"weston.stderr").open("wb") as err:
    compositor=subprocess.Popen([weston,"--backend=headless","--renderer=noop","--shell=kiosk-shell.so","--fake-seat","--no-config","--socket=clipboard-resource-proof","--width=320","--height=200","--log="+str(log)],env=env,stdout=subprocess.DEVNULL,stderr=err)
    try:
        sock=Path(env["XDG_RUNTIME_DIR"])/env["WAYLAND_DISPLAY"]
        for _ in range(100):
            if sock.exists() or compositor.poll() is not None:
                break
            time.sleep(.02)
        if not sock.exists():
            raise RuntimeError("Private Weston did not start: "+(log.read_text() if log.exists() else (root/"weston.stderr").read_text()))
        with (root/"watcher.stderr").open("wb") as watchererr:
            watch=subprocess.Popen(["wl-paste","--type","text","--watch","true"],env=env,stdout=subprocess.DEVNULL,stderr=watchererr)
            time.sleep(.2)
            if watch.poll() is not None:
                report["watcher_supported"]=False
                report["watcher_error"]=(root/"watcher.stderr").read_text()
            else:
                def usage():
                    status=dict(l.split(":",1) for l in (Path("/proc")/str(watch.pid)/"status").read_text().splitlines() if ":" in l)
                    fields=(Path("/proc")/str(watch.pid)/"stat").read_text().split()
                    return {"rss_kib":int(status["VmRSS"].split()[0]),"hwm_kib":int(status["VmHWM"].split()[0]),"cpu_ticks":int(fields[13])+int(fields[14])}
                before=usage()
                time.sleep(5)
                after=usage()
                report.update(watcher_supported=True,before=before,after=after,idle_seconds=5,cpu_seconds=(after["cpu_ticks"]-before["cpu_ticks"])/os.sysconf("SC_CLK_TCK"),clock_ticks_per_second=os.sysconf("SC_CLK_TCK"))
    finally:
        if watch and watch.poll() is None:
            watch.terminate()
            watch.wait(timeout=3)
        compositor.terminate()
        compositor.wait(timeout=3)
        report["weston_exit"]=compositor.returncode
        if compositor.returncode not in (0,-15):
            report["unexpected_weston_log"]=(log.read_text() if log.exists() else (root/"weston.stderr").read_text())[-3000:]
(root/"result.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
