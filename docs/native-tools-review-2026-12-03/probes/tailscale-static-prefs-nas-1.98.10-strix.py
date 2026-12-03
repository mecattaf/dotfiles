import json, os, pathlib, shutil, subprocess, tempfile, time
assert pathlib.Path("/proc/1/comm").read_text().strip() == "bwrap"
assert len(pathlib.Path("/proc/net/route").read_text().strip().splitlines()) == 1
binary = "/nix/store/y03h2ngpf5w7255v2zfzjhjza6gilzkq-tailscale-1.98.10/bin"
root = pathlib.Path(tempfile.mkdtemp(prefix="tailscale-static-prefs-"))
sock = root / "tailscaled.sock"
env = dict(os.environ, HOME=str(root), XDG_CACHE_HOME=str(root / "cache"), XDG_STATE_HOME=str(root / "xdgstate"))
log = (root / "daemon.log").open("w")
daemon = subprocess.Popen([binary+"/tailscaled", "--tun=userspace-networking", "--socket="+str(sock), "--state="+str(root/"state"), "--port=0"], stdout=log, stderr=subprocess.STDOUT, env=env)
def cli(*args):
    return subprocess.run([binary+"/tailscale", "--socket="+str(sock), *args], env=env, capture_output=True, text=True, timeout=15)
result = {"version":"1.98.10", "network":"private namespace with no routes","credentials":"fresh unenrolled state, no credentials copied","cases":[]}
try:
    for _ in range(50):
        if sock.exists(): break
        if daemon.poll() is not None: raise RuntimeError("private daemon exited; log at "+str(root))
        time.sleep(.1)
    state = json.loads(cli("status", "--json").stdout)
    result["before"] = {"backend":state.get("BackendState"),"peer_count":len(state.get("Peer") or {})}
    cases = {
        "coordinator":["--hostname=probe-coordinator","--accept-dns=false","--ssh=false","--accept-routes=false","--exit-node="],
        "client":["--hostname=probe-client","--accept-dns=true","--ssh=false","--accept-routes=true","--exit-node="],
        "router":["--hostname=probe-router","--accept-dns=false","--ssh=false","--advertise-routes=10.42.0.0/24","--advertise-exit-node","--accept-routes=false"]
    }
    for name,flags in cases.items():
        applied = cli("set", *flags)
        prefs = json.loads(cli("debug", "prefs").stdout)
        result["cases"].append({"name":name,"returncode":applied.returncode,"stderr":applied.stderr.strip(),"flags":flags,"prefs":{k:prefs.get(k) for k in ["Hostname","CorpDNS","RunSSH","RouteAll","ExitNodeID","ExitNodeIP","AdvertiseRoutes"]}})
    result["after"] = {"backend":json.loads(cli("status","--json").stdout).get("BackendState")}
    print(json.dumps(result, indent=2))
finally:
    daemon.terminate()
    try: daemon.wait(timeout=5)
    except subprocess.TimeoutExpired: daemon.kill(); daemon.wait()
    log.close()
    shutil.rmtree(root)
