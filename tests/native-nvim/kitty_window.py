#!/usr/bin/env python3
"""Actual Kitty/hc independent editor-window regression; private Xvfb or Domicile.

No live desktop, terminal input or clipboard is touched. A mock local editor
lets the production NAS launcher prove acknowledgement, origin binding and loss recovery.
"""
import argparse
import hashlib
import json
import os
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
assert Path('/proc/1/comm').read_text().strip()=='bwrap','runtime-test required'
assert not Path(f'/run/user/{os.getuid()}/systemd/private').exists()
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--kitty', type=Path, required=True)
parser.add_argument('--hc', type=Path, required=True)
display_group = parser.add_mutually_exclusive_group(required=True)
display_group.add_argument('--xvfb', type=Path)
display_group.add_argument('--domicile', action='store_true',
                           help='use the disposable Domicile in this runtime-test namespace')
parser.add_argument('--dri-drivers', help='software Mesa drivers, if not found by the GL loader')
parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[2])
args = parser.parse_args()
root=Path(tempfile.mkdtemp(prefix='hc-kitty-window-',dir=os.environ.get('TMPDIR','/tmp')))
print('ROOT='+str(root),flush=True)
kitty=args.kitty.resolve()
kitten=kitty.parent/'kitten'
hc=args.hc.resolve()
xvfb=args.xvfb.resolve() if args.xvfb else None
backend='wayland' if args.domicile else 'x11'
source=args.source_root/'home/dot_local/bin/nvim-remote'
for n in ['bin','run','config/herdr-core','state','cache','data']:(root/n).mkdir(parents=True,exist_ok=True)
(root/'bin/kitten').symlink_to(kitten)
(root/'config/herdr-core/config.toml').write_text('notes=false\nheadless="120x40"\n')
env={'HOME':str(root),'PATH':str(root/'bin')+':'+os.environ['PATH'],'USER':os.environ.get('USER','tom'),'LANG':'C.UTF-8','XDG_RUNTIME_DIR':str(root/'run'),'XDG_CONFIG_HOME':str(root/'config'),'XDG_STATE_HOME':str(root/'state'),'XDG_CACHE_HOME':str(root/'cache'),'XDG_DATA_HOME':str(root/'data'),'HC_SESSION':'windowtest','HC_SETTLE_MS':'0','PROBE_ROOT':str(root),'LIBGL_ALWAYS_SOFTWARE':'1'}
if args.dri_drivers:env['LIBGL_DRIVERS_PATH']=args.dri_drivers
ui=r'''import json,os,signal,subprocess,sys,time
from pathlib import Path
r=Path(os.environ['PROBE_ROOT'])
case=(r/'case').read_text()
with open(r/'ui-runs.jsonl','a') as f:f.write(json.dumps({'case':case,'argv':sys.argv[1:]})+'\n')
(r/('ui-'+case+'.json')).write_text(json.dumps({'argv':sys.argv[1:],'window_id':os.environ.get('KITTY_WINDOW_ID'),'cwd':os.getcwd(),'hold':os.environ.get('KITTY_HOLD')}))
end=time.monotonic()+15
while not (r/('ui-'+case+'-release')).exists() and time.monotonic()<end:time.sleep(.03)
if case=='signal':os.kill(os.getpid(),signal.SIGTERM)
sys.exit(7)
'''
(root/'bin/nvim-remote').write_text('#!'+sys.executable+'\n'+ui);(root/'bin/nvim-remote').chmod(0o755)
worker=r'''import json,os,subprocess,sys,time
from pathlib import Path
r=Path(os.environ['PROBE_ROOT']);case=sys.argv[1]
if case=='ack':
 (r/'worker-ready').touch()
 end=time.monotonic()+25
 while not (r/'worker-go').exists() and time.monotonic()<end:time.sleep(.03)
e=dict(os.environ);e['NVIM_REMOTE_ROLE']='brain';e.pop('KITTY_LISTEN_ON',None)
(r/'case').write_text(case)
started=time.monotonic()
p=subprocess.run([os.environ['PROBE_LAUNCHER'],'--directory',str(r/'nas-only-directory'),'--',"a 'quoted' `literal`.md"],env=e)
(r/('worker-result-'+case+'.json')).write_text(json.dumps({'returncode':p.returncode,'elapsed':time.monotonic()-started}))
print('LAUNCH_RETURNED',case,flush=True)
time.sleep(25)
'''
(root/'worker.py').write_text(worker)
viewer=r'''import os,subprocess,time
from pathlib import Path
r=Path(os.environ['PROBE_ROOT'])
p=subprocess.Popen([os.environ['PROBE_HC'],'attach',os.environ['PROBE_TID']])
(r/'viewer-pid').write_text(str(p.pid))
code=p.wait()
(r/'viewer-disconnected').write_text(str(code))
time.sleep(30)
'''
(root/'viewer.py').write_text(viewer)
env['PROBE_LAUNCHER']=str(source)
logs={'kitty_binary':str(kitty),'hc_binary':str(hc),'xvfb_binary':str(xvfb),
      'launcher':str(source),'launcher_sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
processes=[]
core_started=False
def wait_file(path,timeout=15):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  if path.exists():return
  time.sleep(.04)
 raise AssertionError('missing '+str(path))
def run(argv,timeout=10):
 p=subprocess.run([str(x) for x in argv],env=env,cwd=root,text=True,capture_output=True,timeout=timeout)
 assert p.returncode==0,(argv,p.returncode,p.stdout,p.stderr)
 return p.stdout
try:
 if args.domicile:
  runtime=Path(os.environ['XDG_RUNTIME_DIR']).resolve()
  wayland=(runtime/os.environ['WAYLAND_DISPLAY']).resolve()
  ipc=Path(os.environ['DOMICILE_SOCK']).resolve()
  assert wayland.is_socket() and wayland.parent==runtime
  assert ipc.is_socket() and ipc.parent==runtime
  assert not json.loads(subprocess.check_output(['domicile','list-windows','--json'])), 'expected an empty test desktop'
  env['WAYLAND_DISPLAY']=str(wayland)
 else:
  xf=open(root/'xvfb.log','w')
  xp=subprocess.Popen([str(xvfb),'-displayfd','1','-screen','0','1024x768x24','-nolisten','tcp','-ac','-noreset'],env=env,stdout=subprocess.PIPE,stderr=xf,text=True);processes.append(xp)
  assert select.select([xp.stdout],[],[],8)[0], 'Xvfb display timeout'
  display=xp.stdout.readline().strip();assert display.isdigit(),(display,(root/'xvfb.log').read_text());env['DISPLAY']=':'+display
 start=json.loads(run([hc,'--json','server','start']));logs['core_start']=start;core_started=True
 terminal=json.loads(run([hc,'--json','run','--bg','--no-parent','--no-notify','--name','editor-launch','--cwd',root,'--',sys.executable,root/'worker.py','ack']));logs['terminal']=terminal
 tid=terminal.get('address') or terminal.get('id') or terminal.get('terminal',{}).get('id');assert tid,terminal
 wait_file(root/'worker-ready')
 env['PROBE_HC']=str(hc);env['PROBE_TID']=tid
 sock=root/'kitty.sock'
 kl=open(root/'kitty.log','w')
 # The real terminal overrides shell with its NAS launcher. Substitute a
 # sentinel to ensure the held editor can't silently open a fresh station.
 nas_shell=root/'bin/domicile-terminal'
 nas_shell.write_text('#!'+sys.executable+'\nfrom pathlib import Path\nPath('+repr(str(root/'unexpected-station'))+').touch()\n')
 nas_shell.chmod(0o755)
 kp=subprocess.Popen([str(kitty),'--class','domicile-terminal','--config','NONE','--override','linux_display_server='+backend,'--override','allow_remote_control=yes','--override','shell='+str(nas_shell),'--override','shell_integration=disabled','--override','confirm_os_window_close=0','--listen-on','unix:'+str(sock),sys.executable,str(root/'viewer.py')],env=env,cwd=root,stdout=kl,stderr=kl);processes.append(kp)
 wait_file(sock)
 def rc(*argv):return run([kitten,'@','--to','unix:'+str(sock),*argv])
 def windows():return [w for o in json.loads(rc('ls')) for t in o['tabs'] for w in t['windows']]
 ws=windows();assert len(ws)==1,ws
 origin=ws[0]['id'];logs['origin']=origin
 other=int(rc('launch','--type=tab','--',shutil.which('sleep'),'30').strip());logs['other']=other
 active_tabs=[t for o in json.loads(rc('ls')) for t in o['tabs'] if t['is_active']]
 assert len(active_tabs)==1 and [w['id'] for w in active_tabs[0]['windows']]==[other], active_tabs
 rc('set-user-vars','--match','id:'+str(origin),'hc_addr=nas/t1')
 (root/'worker-go').touch()
 wait_file(root/'ui-ack.json')
 info=json.loads((root/'ui-ack.json').read_text())
 assert info['argv']==['--ui','--directory',str(root/'nas-only-directory'),'--',"a 'quoted' `literal`.md"], info
 assert info['cwd']==str(root),info
 editor_id=int(info['window_id'])
 os_windows=json.loads(rc('ls'))
 origin_os=next(o['id'] for o in os_windows if any(w['id']==origin for t in o['tabs'] for w in t['windows']))
 editor_os=next(o['id'] for o in os_windows if any(w['id']==editor_id for t in o['tabs'] for w in t['windows']))
 assert editor_os!=origin_os,(origin_os,editor_os,os_windows)
 classes={o['id']:o['wm_class'] for o in os_windows}
 assert classes[origin_os]=='domicile-terminal' and classes[editor_os]=='domicile-editor',classes
 if args.domicile:
  end=time.monotonic()+5
  while True:
   live=json.loads(subprocess.check_output(['domicile','list-windows','--json']))
   apps=sorted(w['app'] for w in live if w['pid']==kp.pid)
   if apps==['domicile-editor','domicile-terminal']:break
   assert time.monotonic()<end,live
   time.sleep(.05)
  logs['wayland_apps']=apps
 wait_file(root/'worker-result-ack.json')
 ack=json.loads((root/'worker-result-ack.json').read_text())
 assert ack['returncode']==0,ack
 assert not (root/'ui-ack-release').exists()
 editor=next(w for w in windows() if w['id']==editor_id)
 assert not editor['user_vars'].get('hc_addr'),editor
 logs['acknowledged']={'returncode':0,'while_editor_open':True,'origin_os':origin_os,'editor_os':editor_os,
                       'editor_user_vars':editor['user_vars'],'argv':info['argv'],'local_cwd':info['cwd']}
 # Lose only the original viewer, as when its SSH stream ends. Keep the
 # Kitty base window alive; the independent local editor then exits.
 os.kill(int((root/'viewer-pid').read_text()),15)
 wait_file(root/'viewer-disconnected')
 (root/'ui-ack-release').touch()
 end=time.monotonic()+8
 while time.monotonic()<end:
  assert not (root/'unexpected-station').exists(), 'held editor opened a fresh NAS station'
  editor=next(w for w in windows() if w['id']==editor_id)
  if any(Path(p['cmdline'][0]).name=='fish' for p in editor['foreground_processes'] if p.get('cmdline')):break
  time.sleep(.05)
 else:raise AssertionError('native hold did not leave local fish in the editor window')
 assert not editor['user_vars'].get('hc_addr'),editor
 rc('send-text','--match','id:'+str(editor_id),"string join '' HELD_ WINDOW_OK\r")
 end=time.monotonic()+5
 while time.monotonic()<end:
  if 'HELD_WINDOW_OK' in rc('get-text','--match','id:'+str(editor_id),'--extent=screen'):break
  time.sleep(.05)
 else:raise AssertionError('held editor window did not have an interactive local fish')
 logs['held_after_editor_exit']={'window_id':editor_id,'os_window_id':editor_os,'interactive_local_fish':True,'automatic_reopen':False}
 second=int(rc('launch','--type=tab','--',str(hc),'attach',tid).strip())
 end=time.monotonic()+5
 while time.monotonic()<end:
  if 'LAUNCH_RETURNED ack' in rc('get-text','--match','id:'+str(second),'--extent=screen'):break
  time.sleep(.05)
 else:raise AssertionError('reattached station did not show returned NAS command')
 logs['viewer_drop_after_ack_leaves_no_wait']=True
 # No viewer can receive this terminal's launch request. The native
 # acknowledgement timeout must return a failure, without retrying a launch.
 lost=json.loads(run([hc,'--json','run','--bg','--no-parent','--no-notify','--name','lostack',
                       '--cwd',root,'--',sys.executable,root/'worker.py','lostack']))
 wait_file(root/'worker-result-lostack.json',timeout=15)
 lost_result=json.loads((root/'worker-result-lostack.json').read_text())
 assert lost_result['returncode']!=0,lost_result
 assert 9<=lost_result['elapsed']<15,lost_result
 ui_runs=[json.loads(line) for line in (root/'ui-runs.jsonl').read_text().splitlines()]
 assert len(ui_runs)==1 and ui_runs[0]['case']=='ack',ui_runs
 logs['lost_ack']={'result':lost_result,'automatic_retry':False,'local_ui_runs':len(ui_runs)}
 logs['passed']=True;logs['scope']=f'private {backend}/Kitty/hc (exact versions in binary_versions); production NAS nvim-remote creates a separate OS window and returns after acknowledgement; local fish remains after mock editor exits; missing acknowledgement fails in10s without a duplicate; no live desktop or clipboard'
 logs['binary_versions']={'kitty':run([kitty,'--version']).strip(),'hc':run([hc,'--version']).strip()}
 logs['source_root']=str(args.source_root)
 (root/'results.json').write_text(json.dumps(logs,indent=2)+'\n')
 print('OS_WINDOW_HC_NATIVE_HOLD=PASS',flush=True)
except BaseException:
 print('KITTY_LOG='+((root/'kitty.log').read_text() if (root/'kitty.log').exists() else ''),flush=True)
 print('HC_READ='+run([hc,'read','editor-launch']) if (root/'worker-ready').exists() else 'no worker',flush=True)
 raise
finally:
 for p in reversed(processes):
  if p.poll() is None:
   p.terminate()
   try:p.wait(timeout=4)
   except subprocess.TimeoutExpired:p.kill();p.wait()
 if core_started:run([hc,'server','stop'])
