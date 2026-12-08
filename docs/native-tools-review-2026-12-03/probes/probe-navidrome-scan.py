#!/usr/bin/env python3
"""Private reproduction of the maintained scan helper's error contract."""
import json, os, pathlib, subprocess, tempfile

assert pathlib.Path('/proc/1/comm').read_text().strip() == 'bwrap'
assert not pathlib.Path(f'/run/user/{os.getuid()}/systemd/private').exists()
root = pathlib.Path(tempfile.mkdtemp(prefix='scan-helper-', dir='/tmp'))
(root/'bin').mkdir()
credentials = root/'dummy-credentials'
credentials.write_text('NAVIDROME_USER=fixture\nNAVIDROME_PASSWORD=dummy-not-a-secret\n')
source = pathlib.Path('/tmp/navidrome-scan-original.fish').read_text()
assert source.count('/run/agenix/navidrome-credentials') == 1
# Source the whole inspected standalone function, changing only its credential path.
(root/'navidrome-scan.fish').write_text(source.replace('/run/agenix/navidrome-credentials', str(credentials)))
(root/'bin/curl').write_text('''#!/usr/bin/env python3
import json,os,sys
case=os.environ['SCAN_CASE']
status=any('/getScanStatus?' in a for a in sys.argv)
if status and case=='status_timeout': raise SystemExit(28)
failed=(status and case=='status_api_error') or (not status and case=='start_api_error')
if failed:
 print(json.dumps({'subsonic-response':{'status':'failed','error':{'code':40,'message':'fixture error'}}},separators=(',',':')))
elif status and case=='pretty_still_scanning':
 print(json.dumps({'subsonic-response':{'status':'ok','scanStatus':{'scanning':True,'count':123}}},indent=2))
else:
 print(json.dumps({'subsonic-response':{'status':'ok','scanStatus':{'scanning':False,'count':123}}},separators=(',',':')))
''')
(root/'bin/curl').chmod(0o755)
env=dict(os.environ, PATH=str(root/'bin')+':/run/current-system/sw/bin:/etc/profiles/per-user/tom/bin', NAVIDROME_URL='http://fixture.invalid')
fish_binary=env.get('CLI_AUDIT_FISH','fish')
results={}
for case in ('normal_complete','status_timeout','status_api_error','start_api_error','pretty_still_scanning'):
 env['SCAN_CASE']=case
 p=subprocess.run([fish_binary,'--no-config','-c','source $argv[1]; navidrome-scan',str(root/'navidrome-scan.fish')],env=env,capture_output=True,text=True,timeout=8)
 results[case]={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr,'claims_complete':'Scan complete' in p.stdout}
 assert p.returncode==0 and results[case]['claims_complete'], (case,results[case])
report={'root':str(root),'source':'canonical home/dot_config/fish/functions/navidrome-scan.fish at cdf6dcc8','fish_version':subprocess.check_output([fish_binary,'--version'],text=True).strip(),'scope':'Only a private canned curl and dummy credentials; no network/service/real credential access','cases':results,'reproduced':True}
(root/'results.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
