#!/usr/bin/env python3
import os,sys,pathlib,tempfile,subprocess,json,time,select,pty,signal,shlex,fcntl,termios,struct,socket,threading,base64,hashlib,statistics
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
key=(ROOT/'host-key.pub').read_text().split();(ROOT/'known_hosts').write_text('[127.0.0.1]:'+str(PORT)+' '+key[0]+' '+key[1]+'\n')
(ROOT/'ssh_config').write_text('\n'.join(['Host nas',' HostName 127.0.0.1',' Port '+str(PORT),' User tom',' IdentityFile '+str(ROOT/'client-key'),' IdentitiesOnly yes',' UserKnownHostsFile '+str(ROOT/'known_hosts'),' GlobalKnownHostsFile /dev/null',' StrictHostKeyChecking yes',' ConnectTimeout 2',' ServerAliveInterval 15',' ServerAliveCountMax 3',' LogLevel ERROR'])+'\n')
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
tty.setraw(0);os.write(1,b'READY-PERSISTENT-PROGRAM');seq=0
while True:
 b=os.read(0,1)
 if not b:break
 with root.joinpath('input.bin').open('ab') as stream:stream.write(b)
 os.write(1,b'GOT_'+str(seq).encode()+b'_'+b.hex().encode()+b'_END');seq+=1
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
upload=None
try:
 wait(lambda:sshd.poll() is None and socket.socket().connect_ex(('127.0.0.1',PORT))==0,3)
 remote('server','start');local('server','start')
 local('machine','add','nas');wait(lambda:state()=='connected')
 local('run','--bg','--on','nas','python3',str(ROOT/'worker.py'))
 program_pid=int(wait(lambda:(ROOT/'worker-pid').read_text() if (ROOT/'worker-pid').exists() else None))
 core_before=remote('server','status');machine_before=local('machine','ls')['machines'][0]
 master,slave=pty.openpty();fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',40,120,0,0))
 child=subprocess.Popen([HC,'attach','nas/t1'],env=LOCAL,stdin=slave,stdout=slave,stderr=slave,start_new_session=True);os.close(slave)
 ui={'p':child,'fd':master,'output':bytearray()};shown(b'READY-PERSISTENT-PROGRAM')
 seq=0
 def echo():
  global seq
  b=bytes([65+seq%26]);marker=b'GOT_'+str(seq).encode()+b'_'+b.hex().encode()+b'_END'
  started=time.perf_counter_ns();os.write(master,b);shown(marker,5);elapsed=(time.perf_counter_ns()-started)/1e6;seq+=1
  return elapsed
 def aggregate(samples):
  ordered=sorted(samples)
  return {'n':len(samples),'median_ms':statistics.median(samples),'p95_ms':ordered[min(len(ordered)-1,int(.95*len(ordered)))],'max_ms':max(samples),'samples_ms':samples}
 baseline=[]
 for _ in range(30):baseline.append(echo());time.sleep(.025)
 # This second SSH connection carries only native hc RPC, to the EXISTING remote core.
 argv=[SSH,'-F',str(ROOT/'ssh_config'),'-T','-o','ControlMaster=no','-o','ControlPath=none','nas','herdr-core connect']
 upload=subprocess.Popen(argv,env=LOCAL,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=(ROOT/'put-ssh.log').open('w'))
 def read_line(fd,seconds=15):
  data=b'';deadline=time.monotonic()+seconds
  while not data.endswith(b'\n'):
   if not select.select([fd],[],[],max(0,deadline-time.monotonic()))[0]:raise TimeoutError('independent RPC')
   b=os.read(fd,1)
   if not b:raise EOFError('independent RPC closed')
   data+=b
  return json.loads(data)
 upload.stdin.write(json.dumps({'jsonrpc':'2.0','id':0,'method':'hello','params':{}}).encode()+b'\n');upload.stdin.flush()
 hello=read_line(upload.stdout.fileno());assert hello['result']['core']['id']==machine_before['id'],(hello,machine_before)
 data=bytes(range(256))*1024
 request=json.dumps({'jsonrpc':'2.0','id':1,'method':'terminal.put','params':{'terminal':'t1','name':'synthetic-image.png','data':base64.b64encode(data).decode()}}).encode()+b'\n'
 done=threading.Event();completion={};RATE=100000
 def send_put():
  started=time.perf_counter()
  try:
   for pos in range(0,len(request),4096):
    chunk=request[pos:pos+4096];upload.stdin.write(chunk);upload.stdin.flush();time.sleep(len(chunk)/RATE)
   completion['reply']=read_line(upload.stdout.fileno());completion['elapsed_s']=time.perf_counter()-started
  except Exception as error:completion['error']=repr(error)
  finally:done.set()
 thread=threading.Thread(target=send_put);thread.start();active=[];all_during=[]
 for _ in range(120):
  busy=not done.is_set();value=echo();all_during.append(value)
  if busy:active.append(value)
  time.sleep(.025)
 thread.join(timeout=20);assert done.is_set() and 'error' not in completion,completion
 reply=completion['reply'];assert 'result' in reply,reply
 path=P(reply['result']['path']);assert path.read_bytes()==data
 upload.stdin.close();upload.wait(timeout=5);assert upload.returncode==0
 assert child.poll() is None and int((ROOT/'worker-pid').read_text())==program_pid
 core_after=remote('server','status');assert core_before['pid']==core_after['pid'];assert len(stations())==1;assert len(local('machine','ls')['machines'])==1
 assert len(active)>=40,len(active)
 after=[]
 for _ in range(30):after.append(echo());time.sleep(.025)
 landed={'path':str(path),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'file_mode':oct(path.stat().st_mode&0o777),'parent_mode':oct(path.parent.stat().st_mode&0o777),'same_core_id':hello['result']['core']['id'],'same_core_pid':core_after['pid'],'same_program_pid':program_pid,'same_attach_pid':child.pid,'machine_associations':1,'stations':1}
 os.write(master,b'\x1c');wait(lambda:child.poll() is not None,5);assert path.exists()
 alive_after_detach=int((ROOT/'worker-pid').read_text())==program_pid
 remote('kill','t1');remote('rm','t1');assert not path.exists()
 result={'scope':'Actual independent SSH -T/nonmultiplexed connection -> native hc connect -> SAME private NAS core while original native machine viewer stays attached; only uploaderstdin artificially100kB/s, not physicalWiFi/TCPshare simulation','passed':True,'baseline':aggregate(baseline),'during_upload':aggregate(active),'whole_upload_observation':aggregate(all_during),'after_upload':aggregate(after),'upload':completion,'upload_wire_bytes_per_s':RATE,'upload_wire_bytes':len(request),'landed':landed,'exists_after_detach':True,'program_alive_after_detach':alive_after_detach,'deleted_after_record_removal':True,'root':str(ROOT),'ssh_argv':argv,'remote_python_staging':False,'fixture_note':'private SSH ForceCommand shim sets isolated environment only; native hc writes payload'}
 (ROOT/'put-independent-results.json').write_text(json.dumps(result,indent=2)+'\n');(BASE/'independent-native-put-results.json').write_text(json.dumps(result,indent=2)+'\n');print('RESULT='+json.dumps(result),flush=True)

finally:
 GATE.set();STOP.set();listener.close();drop_peers()
 if upload is not None and upload.poll() is None:upload.terminate();upload.wait(timeout=3)
 if ui:
  (ROOT/'terminal.bin').write_bytes(ui['output'])
  if ui['p'].poll() is None:ui['p'].terminate();ui['p'].wait(timeout=3)
  os.close(ui['fd'])
 for env in [LOCAL,REMOTE]:
  subprocess.run([HC,'server','stop'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=5)
 sshd.terminate();sshd.wait(timeout=3);sshdlog.close();local_log.close();remote_log.close()
