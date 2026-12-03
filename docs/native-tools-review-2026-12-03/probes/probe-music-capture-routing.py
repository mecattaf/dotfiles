#!/usr/bin/env python3
"""Exercise real prepare() routing with fake process calls and no cookies."""
import json, os, pathlib, subprocess, sys, tempfile
from unittest.mock import patch
assert pathlib.Path('/proc/1/comm').read_text().strip() == 'bwrap'
assert not pathlib.Path(f'/run/user/{os.getuid()}/systemd/private').exists()
sys.path.insert(0,'/tmp/music-acquire-cli-audit-20261203')
from music_acquire.backend import LiveBackend

root=pathlib.Path(tempfile.mkdtemp(prefix='music-route-',dir='/tmp'))
results={}
for name,no_capture,host,target in [
 ('disabled_capture_still_probes',True,'nas','strix'),
 ('canonical_host_legacy_target_self_ssh',False,'strix-coordinator','strix'),
 ('canonical_target_uses_local_probe',False,'strix-coordinator','strix-coordinator'),
]:
 backend=LiveBackend.__new__(LiveBackend)
 backend.no_capture=no_capture;backend.capture_host=target
 backend.environ={'MUSIC_ACQUIRE_SC_COOKIES':str(root/'absent-sc'), 'MUSIC_ACQUIRE_YT_COOKIES':str(root/'absent-yt')}
 backend.sc_cookie=root/'sc-cookie';backend.yt_cookie=root/'yt-cookie'
 calls=[]
 def fake_run(argv,**kwargs):
  calls.append({'argv':argv,'timeout':kwargs.get('timeout')})
  return subprocess.CompletedProcess(argv,0 if argv[0]=='ssh' else 3,'ready\n','')
 backend._run=fake_run
 with patch('music_acquire.backend.socket.gethostname',return_value=host):
  capture=backend.prepare()
 results[name]={'requested':capture['requested'],'host':capture['host'],'calls':calls}
assert results['disabled_capture_still_probes']['requested'] is False
assert results['disabled_capture_still_probes']['calls'][0]['argv'][0]=='ssh'
assert results['canonical_host_legacy_target_self_ssh']['calls'][0]['argv'][0]=='ssh'
assert results['canonical_target_uses_local_probe']['calls'][0]['argv'][0]=='systemctl'
report={'root':str(root),'source':'music-acquire2026.08.13 at canonical cdf6dcc8','scope':'Real prepare() with mocked subprocess boundary, missing private cookie paths, hostname controls; no real service/network/cookie access','cases':results,'reproduced':True}
(root/'results.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
