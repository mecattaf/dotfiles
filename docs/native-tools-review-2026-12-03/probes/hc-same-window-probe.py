#!/usr/bin/env python3
import os,sys,pathlib,tempfile,subprocess,json,time,select,pty,signal,shlex,fcntl,termios,struct,socket,threading
P=pathlib.Path
assert P('/proc/1/comm').read_text().strip()=='bwrap'
assert not P('/run/user/1000/systemd/private').exists()
BASE=P('/tmp/dotfiles-next-pass-20261203');BASE.mkdir(exist_ok=True)
ROOT=P(tempfile.mkdtemp(prefix='hc-recovery-',dir=BASE))
HC='/etc/profiles/per-user/tom/bin/herdr-core';SSH='/run/current-system/sw/bin/ssh'
for seat in ['client','server']:
 for name in ['home','run','state','config/herdr-core']:(ROOT/seat/name).mkdir(parents=True,exist_ok=True)
for name in ['bin']:(ROOT/name).mkdir()
envbase={'PATH':'/run/current-system/sw/bin:/etc/profiles/per-user/tom/bin','USER':'tom','LANG':'C.UTF-8','TERM':'xterm-kitty'}
def seat_env(seat):
 return dict(envbase,HOME=str(ROOT/seat/'home'),XDG_RUNTIME_DIR=str(ROOT/seat/'run'),XDG_STATE_HOME=str(ROOT/seat/'state'),XDG_CONFIG_HOME=str(ROOT/seat/'config'))
REMOTE=seat_env('server');LOCAL=seat_env('client')
(ROOT/'client/config/herdr-core/config.toml').write_text('machine_timeout = 2.0\n')
LOCAL['HC_HEARTBEAT_MS']='500';REMOTE['HC_HEARTBEAT_MS']='500'
local_log=(ROOT/'client-core.log').open('w');remote_log=(ROOT/'server-core.log').open('w')
def call(env,*args):
 r=subprocess.run([HC,'--json',*args],env=env,text=True,capture_output=True,timeout=15)
 if r.returncode:raise AssertionError((args,r.returncode,r.stdout,r.stderr))
 return json.loads(r.stdout)
def remote(*args):return call(REMOTE,*args)
def local(*args):return call(LOCAL,*args)
for name in ['host-key','client-key']:
 subprocess.run(['/run/current-system/sw/bin/ssh-keygen','-q','-t','ed25519','-N','','-f',str(ROOT/name)],check=True)
(ROOT/'authorized_keys').write_text((ROOT/'client-key.pub').read_text());(ROOT/'authorized_keys').chmod(0o600)
probe=socket.socket();probe.bind(('127.0.0.1',0));PORT=probe.getsockname()[1];probe.close()
GATE=threading.Event();GATE.set();OFFLINE=threading.Event();STOP=threading.Event();PEERS=[]
listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen();listener.settimeout(.1);PROXY_PORT=listener.getsockname()[1]
def proxy_pair(front):
 back=None
 try:
  if OFFLINE.is_set():return
  back=socket.create_connection(('127.0.0.1',PORT),timeout=2);PEERS.extend([front,back])
  while not STOP.is_set():
   if not GATE.wait(.03):continue
   ready,_,_=select.select([front,back],[],[],.03)
   for source in ready:
    if not GATE.is_set():break
    b=source.recv(65536)
    if not b:return
    (back if source is front else front).sendall(b)
 except (OSError,ValueError):pass
 finally:
  front.close()
  if back:back.close()
def accept():
 while not STOP.is_set():
  try:front,_=listener.accept()
  except socket.timeout:continue
  except OSError:return
  threading.Thread(target=proxy_pair,args=(front,),daemon=True).start()
threading.Thread(target=accept,daemon=True).start()
def drop_peers():
 for peer in list(PEERS):
  try:peer.shutdown(socket.SHUT_RDWR)
  except OSError:pass
  try:peer.close()
  except OSError:pass
key=(ROOT/'host-key.pub').read_text().split();(ROOT/'known_hosts').write_text('[127.0.0.1]:'+str(PROXY_PORT)+' '+key[0]+' '+key[1]+'\n')
(ROOT/'ssh_config').write_text('\n'.join(['Host nas',' HostName 127.0.0.1',' Port '+str(PROXY_PORT),' User tom',' IdentityFile '+str(ROOT/'client-key'),' IdentitiesOnly yes',' UserKnownHostsFile '+str(ROOT/'known_hosts'),' GlobalKnownHostsFile /dev/null',' StrictHostKeyChecking yes',' ConnectTimeout 2',' ServerAliveInterval 15',' ServerAliveCountMax 3',' LogLevel ERROR'])+'\n')
force='#!/etc/profiles/per-user/tom/bin/python3\nimport os\nenv='+repr(REMOTE)+'\nos.chdir(env["HOME"])\nos.execve("/run/current-system/sw/bin/sh",["sh","-c",os.environ["SSH_ORIGINAL_COMMAND"]],env)\n'
(ROOT/'force-command').write_text(force);(ROOT/'force-command').chmod(0o755)
(ROOT/'ssh-wrapper').write_text('#!/run/current-system/sw/bin/sh\nexec '+SSH+' -F '+shlex.quote(str(ROOT/'ssh_config'))+' -T "$@"\n');(ROOT/'ssh-wrapper').chmod(0o755)
LOCAL['HC_SSH']=str(ROOT/'ssh-wrapper')
(ROOT/'sshd_config').write_text('\n'.join(['Port '+str(PORT),'ListenAddress 127.0.0.1','HostKey '+str(ROOT/'host-key'),'PidFile '+str(ROOT/'sshd.pid'),'AuthorizedKeysFile '+str(ROOT/'authorized_keys'),'StrictModes no','PasswordAuthentication no','KbdInteractiveAuthentication no','UsePAM no','PubkeyAuthentication yes','PermitRootLogin no','AllowUsers tom','AllowTcpForwarding no','PermitTTY no','ForceCommand '+str(ROOT/'force-command'),'LogLevel VERBOSE'])+'\n')
sshdlog=(ROOT/'sshd.log').open('w');sshd=subprocess.Popen(['/run/current-system/sw/bin/sshd','-D','-e','-f',str(ROOT/'sshd_config')],stdout=sshdlog,stderr=sshdlog)
worker="""import os,tty,pathlib,threading,time
root=pathlib.Path(__file__).parent
root.joinpath('worker-pid').write_text(str(os.getpid()))
def tick():
 count=0
 while True:
  count+=1
  root.joinpath('progress.tmp').write_text(str(count))
  os.replace(root/'progress.tmp',root/'progress')
  time.sleep(.05)
threading.Thread(target=tick,daemon=True).start()
tty.setraw(0);os.write(1,b'READY-PERSISTENT-PROGRAM')
while True:
 b=os.read(0,1)
 if not b:break
 with root.joinpath('input.bin').open('ab') as stream:stream.write(b)
 os.write(1,b'GOT_'+b.hex().encode()+b'_END')
"""
(ROOT/'worker.py').write_text(worker)
checks=[];ui=None
def record(name,**facts):
 checks.append({'name':name,**facts});print('PASS '+name+' '+json.dumps(facts),flush=True)
def state():return local('machine','ls')['machines'][0]['state']
def wait(predicate,seconds=15):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  if ui:pump(.02)
  result=predicate()
  if result:return result
  time.sleep(.02)
 raise AssertionError('condition timeout')
def pump(dt=.05):
 if not ui or not select.select([ui['fd']],[],[],dt)[0]:return
 try:b=os.read(ui['fd'],65536)
 except OSError:return
 ui['output'].extend(b)
def shown(marker,seconds=15):
 return wait(lambda:marker in ui['output'],seconds)
def input_bytes():return (ROOT/'input.bin').read_bytes() if (ROOT/'input.bin').exists() else b''
def terminal():
 x=remote('get','t1');return x.get('terminal',x)
def stations():return remote('ls')['terminals']
print('ROOT='+str(ROOT),flush=True)
try:
 wait(lambda:sshd.poll() is None and socket.socket().connect_ex(('127.0.0.1',PORT))==0,3)
 remote('server','start');local('server','start')
 added=local('machine','add','nas');wait(lambda:state()=='connected')
 created=local('run','--bg','--on','nas','python3',str(ROOT/'worker.py'))
 address=created.get('terminal',created).get('address','nas/t1')
 pid=int(wait(lambda:(ROOT/'worker-pid').read_text() if (ROOT/'worker-pid').exists() else None))
 master,slave=pty.openpty();fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',40,120,0,0))
 child=subprocess.Popen([HC,'attach','nas/t1'],env=LOCAL,stdin=slave,stdout=slave,stderr=slave,start_new_session=True);os.close(slave)
 ui={'p':child,'fd':master,'output':bytearray()};shown(b'READY-PERSISTENT-PROGRAM')
 os.write(master,b'A');shown(b'GOT_41_END');assert input_bytes()==b'A'
 record('initial_same_window',attach_pid=child.pid,program_pid=pid,address='nas/t1')
 GATE.clear();time.sleep(.12);os.write(master,b'S')
 for _ in range(8):pump(.03)
 assert input_bytes()==b'A';assert child.poll() is None
 GATE.set();shown(b'GOT_53_END');assert input_bytes()==b'AS'
 record('short_same_TCP_stall_resumes_same_attach',attach_pid=child.pid,program_pid=pid)
 OFFLINE.set();drop_peers();wait(lambda:state()=='unreachable');shown(b'lost; reconnecting')
 progress_before=int((ROOT/'progress').read_text())
 assert child.poll() is None
 os.write(master,b'L');time.sleep(.3);assert input_bytes()==b'AS'
 progress_after=int((ROOT/'progress').read_text());assert progress_after>progress_before
 record('SSH_reset_viewer_stays_open_gap_input_not_queued',attach_pid=child.pid,program_pid=pid,machine_state=state(),remote_progress_before=progress_before,remote_progress_after=progress_after)
 OFFLINE.clear();start=time.monotonic();wait(lambda:state()=='connected');time.sleep(.5)
 os.write(master,b'B');shown(b'GOT_42_END');assert input_bytes()==b'ASB';assert child.poll() is None;assert int((ROOT/'worker-pid').read_text())==pid;assert len(stations())==1
 record('SSH_reset_automatic_same_viewer_recovery',attach_pid=child.pid,program_pid=pid,recovery_observed_ms=(time.monotonic()-start)*1000,stations=1)
 GATE.clear();start=time.monotonic();wait(lambda:state()=='unreachable',8);gap_ms=(time.monotonic()-start)*1000;assert child.poll() is None
 drop_peers();os.write(master,b'X');time.sleep(.2);assert input_bytes()==b'ASB';GATE.set();wait(lambda:state()=='connected');time.sleep(.5)
 os.write(master,b'C');shown(b'GOT_43_END');assert input_bytes()==b'ASBC';assert int((ROOT/'worker-pid').read_text())==pid;assert len(stations())==1
 record('silent_blackhole_automatic_same_viewer_recovery',attach_pid=child.pid,program_pid=pid,fixture_dead_detection_ms=gap_ms,stations=1,discarded_gap_input='X')
 old=local('server','status');local_pid=old['pid'];os.kill(local_pid,signal.SIGKILL)
 wait(lambda:child.poll() is not None,5);pump(.05)
 assert int((ROOT/'worker-pid').read_text())==pid;assert len(stations())==1
 record('local_core_death_exits_attach_remote_program_survives',attach_exit=child.returncode,remote_program_pid=pid,manual_reattach_notice=b'lost the core' in ui['output'])
 result={'hc_version':subprocess.check_output([HC,'--version'],text=True).strip(),'root':str(ROOT),'checks':checks,'input':input_bytes().decode(),'scope':'Actual local hc + private real OpenSSH + private remote hc + PTY, no graphical Kitty or real TUI session','fixture_timing':'machine_timeout2s/heartbeat500ms; SSHkeepalive15s count3 unchanged; production retry cap unchanged','production_silence_default':'30s machine timeout +15s heartbeat; retries250ms increasing to30s'}
 (ROOT/'results.json').write_text(json.dumps(result,indent=2)+'\n');(BASE/'hc-same-window-results.json').write_text(json.dumps(result,indent=2)+'\n');print('RESULT='+json.dumps(result),flush=True)
finally:
 GATE.set();STOP.set();listener.close();drop_peers()
 if ui:
  (ROOT/'terminal.bin').write_bytes(ui['output'])
  if ui['p'].poll() is None:ui['p'].terminate();ui['p'].wait(timeout=3)
  os.close(ui['fd'])
 for env in [LOCAL,REMOTE]:
  subprocess.run([HC,'server','stop'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=5)
 sshd.terminate();sshd.wait(timeout=3);sshdlog.close();local_log.close();remote_log.close()
