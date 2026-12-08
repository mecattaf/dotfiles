#!/usr/bin/env python3
import os,sys,pathlib,tempfile,subprocess,json,time,select,pty,signal,shlex,fcntl,termios,struct,socket,threading,base64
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
NVIM='/nix/store/b5ns7hrwg25il4h4k695snjqnl63v381-neovim-unwrapped-0.13.0-nightly+8cf5599/bin/nvim'
SOURCE=P('/tmp/native-nvim-hc-clipboard-20261203')
try:
 wait(lambda:sshd.poll() is None and socket.socket().connect_ex(('127.0.0.1',PORT))==0,3)
 remote('server','start');local('server','start');local('machine','add','nas');wait(lambda:state()=='connected')
 target=ROOT/'clipboard.txt';target.write_text('clip-through-hc\nkept line\n')
 init=ROOT/'init.lua'
 lua='local root = '+json.dumps(str(ROOT))+'\ndofile('+json.dumps(str(SOURCE/'home/dot_config/nvim/lua/options.lua'))+')\n'
 lua+="""
local function facts()
 return {pid=vim.fn.getpid(),server=vim.v.servername,hc=vim.env.HC_TERMINAL_ID,appname=vim.env.NVIM_APPNAME,
 ssh=vim.env.SSH_TTY,herdr=vim.env.HERDR_ENV,dsh=vim.env.DSH_EDITOR_ROOT,
 provider=vim.g.clipboard and vim.g.clipboard.name or 'none',clipboard=vim.o.clipboard,
 lines=vim.api.nvim_buf_get_lines(0,0,-1,true)}
end
vim.api.nvim_create_autocmd('VimEnter',{once=true,callback=function() vim.fn.writefile({vim.json.encode(facts())},root..'/ready.json') end})
vim.api.nvim_create_autocmd('TextYankPost',{callback=function() vim.fn.writefile({vim.json.encode(facts())},root..'/yank.json') end})
"""
 init.write_text(lua)
 local('run','--bg','--on','nas',NVIM,'-u',str(init),'-i','NONE',str(target))
 master,slave=pty.openpty();fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',40,120,0,0))
 child=subprocess.Popen([HC,'attach','nas/t1'],env=LOCAL,stdin=slave,stdout=slave,stderr=slave,start_new_session=True);os.close(slave)
 ui={'p':child,'fd':master,'output':bytearray()}
 def read_json(name):
  p=ROOT/name
  if not p.exists():return None
  try:return json.loads(p.read_text())
  except json.JSONDecodeError:return None
 ready=wait(lambda:read_json('ready.json'))
 assert ready['hc']=='t1' and ready['provider']=='osc52-copy-only',ready
 assert ready.get('appname')!='nvim-remote' and not any(ready.get(k) for k in ['ssh','herdr','dsh']),ready
 for _ in range(5):pump(.03)
 ui['output'].clear();os.write(master,b'dd');yank=wait(lambda:read_json('yank.json'))
 payload=base64.b64encode(b'clip-through-hc\n');shown(b'\x1b]52;c;'+payload,5)
 assert b'\x1b]52;c;?' not in ui['output']
 def lines():
  p=subprocess.run([NVIM,'--server',ready['server'],'--remote-expr',"json_encode(getline(1,'$'))"],env=REMOTE,text=True,capture_output=True,timeout=5)
  assert p.returncode==0,p.stderr
  return json.loads(p.stdout)
 after_dd_lines=lines();assert after_dd_lines==['kept line']
 os.write(master,b'p');wait(lambda:lines()==['kept line','clip-through-hc'])
 assert b'\x1b]52;c;?' not in ui['output']
 result={'passed':True,'root':str(ROOT),'route':'actual Nvim inside private hc terminal -> real SSH/native machine attach -> raw captured client PTY; no Kitty/desktopclipboard','ready':ready,'yank_event':yank,'after_dd_lines':after_dd_lines,'dd_exact_OSC52_payload':payload.decode(),'cached_p_lines':lines(),'clipboard_read_queries':0,'stations':len(stations()),'source_options':str(SOURCE/'home/dot_config/nvim/lua/options.lua')}
 assert result['stations']==1
 (ROOT/'clipboard-results.json').write_text(json.dumps(result,indent=2)+'\n');(BASE/'hc-nvim-clipboard-guard-results.json').write_text(json.dumps(result,indent=2)+'\n');print('RESULT='+json.dumps(result),flush=True)

finally:
 GATE.set();STOP.set();listener.close();drop_peers()
 if ui:
  (ROOT/'terminal.bin').write_bytes(ui['output'])
  if ui['p'].poll() is None:ui['p'].terminate();ui['p'].wait(timeout=3)
  os.close(ui['fd'])
 for env in [LOCAL,REMOTE]:
  subprocess.run([HC,'server','stop'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=5)
 sshd.terminate();sshd.wait(timeout=3);sshdlog.close();local_log.close();remote_log.close()
