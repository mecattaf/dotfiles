import json, os, pathlib, subprocess, sys
from unittest.mock import patch
sys.path.insert(0,"/nix/store/qk5f6xg15qfs90ais3v5z1mp31wq3crz-nixos-rebuild-ng-26.11/lib/python3.14/site-packages")
import nixos_rebuild as nr
from nixos_rebuild import services, nix
calls=[]
def run(args,**kwargs):
    args=[str(a) for a in args]
    calls.append(args)
    if args[0]=="nix-instantiate" and "--find-file" in args:
        return subprocess.CompletedProcess(args,1,"","fixture has no channels or config")
    if args[0]=="test":
        return subprocess.CompletedProcess(args,1,"","fixture has no live systemd bus")
    if args[0] in ["nix-env","/nix/var/nix/profiles/system/bin/switch-to-configuration"]:
        return subprocess.CompletedProcess(args,0,"","")
    raise AssertionError("Unexpected external command "+repr(args))
with patch("subprocess.run", side_effect=run), patch("subprocess.Popen", side_effect=AssertionError("external Popen forbidden")), patch("os.execve", side_effect=AssertionError("exec forbidden")), patch.object(services,"reexec",side_effect=AssertionError("reexec forbidden")), patch.object(nix,"build",side_effect=AssertionError("build forbidden")), patch.object(nix,"build_flake",side_effect=AssertionError("flake build forbidden")):
    nr.execute(["nixos-rebuild","switch","--rollback","--no-reexec","--no-flake","--offline"])
assert any(c[:2]==["nix-env","--rollback"] for c in calls)
assert any(c[0].endswith("/switch-to-configuration") and c[1]=="switch" for c in calls)
print(json.dumps({"fixture":"pinned installed nixos-rebuild-ng 26.11, all subprocess calls intercepted, no activation or profile mutation","argv":["nixos-rebuild","switch","--rollback","--no-reexec","--no-flake","--offline"],"commands":calls,"result":"native path completed with no channel/config, no build, no reexec"},indent=2))
