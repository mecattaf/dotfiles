#!/usr/bin/env python3
import socket,shutil,os,pty,fcntl,termios,struct,subprocess,tempfile,time,select,json,signal,shlex,threading,re
from pathlib import Path
ROOT=Path(tempfile.mkdtemp(prefix='nd-',dir='/tmp'))
NAME="file 'quoted' `literal`.txt"
KITTEN=Path('/nix/store/d4c7gcs7l49ynb4p45kf173hj6zik8gf-kitty-0.50.0/bin/kitten')
assert Path('/proc/1/comm').read_text().strip()=='bwrap'
assert not Path(f'/run/user/{os.getuid()}/systemd/private').exists()
BIN=Path('/nix/store/b5ns7hrwg25il4h4k695snjqnl63v381-neovim-unwrapped-0.13.0-nightly+8cf5599/bin/nvim')
RT=BIN.parent.parent/'share/nvim/runtime'
LD='/nix/store/r3hvhzl5fxhrgn0rfy5g7rda17702pj4-glibc-2.44-57/lib/ld-linux-x86-64.so.2'
LIB='/nix/store/r3hvhzl5fxhrgn0rfy5g7rda17702pj4-glibc-2.44-57/lib:/nix/store/0iv8glcslgfcgn371lbjr5jjw5a6cqir-gcc-15.3.0-lib/lib'
for n in ['bin','local-home','local-config/nvim','local-data','local-state','local-cache','remote-home','remote-config','remote-data','remote-state','remote-cache','seat1/run','seat2/run','seat3/run','remote-seat/run','remote-cwd']:(ROOT/n).mkdir(parents=True,exist_ok=True)
(ROOT/'local-config/nvim/lua').mkdir()
(ROOT/'bin/kitten').symlink_to(KITTEN)
module=Path('/tmp/dotfiles-efficiency-audit-20261203/native-source/home/dot_local/bin/nvim-lua/native_remote.lua').read_text()
(ROOT/'local-config/nvim/lua/native_remote.lua').write_text(module)
INIT=r"""
dofile('/tmp/dotfiles-efficiency-audit-20261203/native-source/home/dot_config/nvim/lua/options.lua')
vim.g.native_config_copied=true
local native=require('native_remote')
local original=native.open
native.open=function(data)
 local root,round=vim.env.PROBE_ROOT,vim.env.PROBE_ROUND
 local before={pid=vim.fn.getpid(),config=vim.g.native_config_copied,vim_did_enter=vim.v.vim_did_enter}
 vim.fn.writefile({vim.json.encode(before)},root..'/callback-before-'..round..'.json')
 original(data)
 local proof={cwd=vim.fn.getcwd(),name=vim.api.nvim_buf_get_name(0),lines=vim.api.nvim_buf_get_lines(0,0,-1,true),pid=vim.fn.getpid(),server=vim.v.servername,ui_count=#vim.api.nvim_list_uis(),copied_config=vim.g.native_config_copied,vim_did_enter=vim.v.vim_did_enter,marker=vim.g.native_nvim_directory}
 vim.fn.writefile({vim.json.encode(proof)},root..'/remote-'..round..'.json')
end
"""
(ROOT/'local-config/nvim/init.lua').write_text(INIT)
(ROOT/'remote-cwd'/NAME).write_text('REMOTE ORIGINAL\n')
(ROOT/'bin/nvim').write_text('#!/run/current-system/sw/bin/sh\nexec '+shlex.join([str(BIN)])+' "$@"\n');(ROOT/'bin/nvim').chmod(0o755)
# Real loopback OpenSSH transport. No access to real keys/configs/agents.
KEYGEN='/run/current-system/sw/bin/ssh-keygen'
for name in ('host-key','client-key'):
 subprocess.run([KEYGEN,'-q','-t','ed25519','-N','','-f',str(ROOT/name)],check=True)
(ROOT/'authorized_keys').write_text((ROOT/'client-key.pub').read_text());(ROOT/'authorized_keys').chmod(0o600)
probe=socket.socket();probe.bind(('127.0.0.1',0));PORT=probe.getsockname()[1];probe.close()
key=(ROOT/'host-key.pub').read_text().split()
# Private TCP proxy simulates a short wireless blackhole, without touching host networking.
GATE=threading.Event();GATE.set()
PROXY_STOP=threading.Event()
listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen();listener.settimeout(.1)
PROXY_PORT=listener.getsockname()[1]
proxy_peers=[]
def proxy_pair(front):
 back=None
 try:
  back=socket.create_connection(('127.0.0.1',PORT),timeout=2)
  proxy_peers.extend([front,back])
  while not PROXY_STOP.is_set():
   if not GATE.wait(.03):continue
   ready,_,_=select.select([front,back],[],[],.03)
   for source in ready:
    # Do not consume a byte after the gate closes.
    if not GATE.is_set():break
    data=source.recv(65536)
    if not data:return
    (back if source is front else front).sendall(data)
 except (OSError,ValueError):pass
 finally:
  front.close()
  if back:back.close()
def proxy_accept():
 while not PROXY_STOP.is_set():
  try:front,_=listener.accept()
  except socket.timeout:continue
  except OSError:return
  threading.Thread(target=proxy_pair,args=(front,),daemon=True).start()
threading.Thread(target=proxy_accept,daemon=True).start()
(ROOT/'known_hosts').write_text('[127.0.0.1]:'+str(PROXY_PORT)+' '+key[0]+' '+key[1]+'\n')
(ROOT/'ssh_config').write_text('\n'.join(['Host nas','  HostName 127.0.0.1','  Port '+str(PROXY_PORT),'  User tom','  IdentityFile '+str(ROOT/'client-key'),'  IdentitiesOnly yes','  UserKnownHostsFile '+str(ROOT/'known_hosts'),'  GlobalKnownHostsFile /dev/null','  StrictHostKeyChecking yes','  SendEnv PROBE_ROUND PROBE_BAD_VERSION','  LogLevel ERROR'])+'\n')
FORCE=r"""#!/etc/profiles/per-user/tom/bin/python3
import os,sys,json
from pathlib import Path
root=Path(__file__).parent
cmd=os.environ.get('SSH_ORIGINAL_COMMAND','')
with open(root/'ssh-calls.jsonl','a') as f:f.write(json.dumps({'command':cmd,'round':os.environ.get('PROBE_ROUND'),'connection':os.environ.get('SSH_CONNECTION')})+'\n')
if os.environ.get('PROBE_BAD_VERSION')=='1' and cmd=='nvim --version':print('NVIM v0.12.4');sys.exit(0)
env={'HOME':str(root/'remote-home'),'PATH':str(root/'bin')+':/run/current-system/sw/bin:/etc/profiles/per-user/tom/bin','LANG':'C.UTF-8','VIMRUNTIME':str(root/'runtime'),'XDG_CONFIG_HOME':str(root/'remote-config'),'XDG_DATA_HOME':str(root/'remote-data'),'XDG_STATE_HOME':str(root/'remote-state'),'XDG_CACHE_HOME':str(root/'remote-cache'),'XDG_RUNTIME_DIR':str(root/'remote-seat/run'),'PROBE_ROOT':str(root),'PROBE_ROUND':os.environ.get('PROBE_ROUND','0'),'SSH_CONNECTION':os.environ.get('SSH_CONNECTION','')}
os.chdir(root/'remote-home')
os.execve('/run/current-system/sw/bin/sh',['sh','-c',cmd],env)
"""
(ROOT/'runtime').symlink_to(RT,target_is_directory=True)
(ROOT/'force-command').write_text(FORCE);(ROOT/'force-command').chmod(0o755)
sshd_conf='\n'.join(['Port '+str(PORT),'ListenAddress 127.0.0.1','HostKey '+str(ROOT/'host-key'),'PidFile '+str(ROOT/'sshd.pid'),'AuthorizedKeysFile '+str(ROOT/'authorized_keys'),'StrictModes no','PasswordAuthentication no','KbdInteractiveAuthentication no','UsePAM no','PubkeyAuthentication yes','PermitRootLogin no','AllowUsers tom','AllowTcpForwarding yes','AllowStreamLocalForwarding yes','PermitTTY no','AcceptEnv PROBE_ROUND PROBE_BAD_VERSION','ForceCommand '+str(ROOT/'force-command'),'LogLevel VERBOSE'])+'\n'
(ROOT/'sshd_config').write_text(sshd_conf)
sshdlog=open(ROOT/'sshd.log','w')
SSHD=subprocess.Popen(['/run/current-system/sw/bin/sshd','-D','-e','-f',str(ROOT/'sshd_config')],stdout=sshdlog,stderr=sshdlog)
end=time.monotonic()+3
while time.monotonic()<end:
 if SSHD.poll() is not None:raise AssertionError(('private sshd failed', (ROOT/'sshd.log').read_text()))
 try:
  check=socket.create_connection(('127.0.0.1',PORT),timeout=.1);check.close();break
 except OSError:time.sleep(.05)
(ROOT/'bin/ssh').write_text('#!/run/current-system/sw/bin/sh\nexec /run/current-system/sw/bin/ssh -F '+shlex.quote(str(ROOT/'ssh_config'))+' "$@"\n');(ROOT/'bin/ssh').chmod(0o755)
(ROOT/'bin/curl').write_text('#!/run/current-system/sw/bin/sh\nexit 7\n');(ROOT/'bin/curl').chmod(0o755)
LOCAL=r'''
local system=vim.system
vim.system=function(cmd,opts,on_exit)
 if cmd[1]=='kitten' or cmd[1]=='ssh' then
  vim.fn.writefile({vim.json.encode({round=vim.env.PROBE_ROUND,argv=cmd})},vim.env.PROBE_ROOT..'/client-commands.jsonl','a')
 end
 return system(cmd,opts,on_exit)
end
vim.env.NVIM_REMOTE_REQUEST=vim.json.encode({directory=vim.env.PROBE_ROOT..'/remote-cwd',files={vim.env.PROBE_FILE},commands={}})
require('native_remote').start()
'''
(ROOT/'connect.lua').write_text(LOCAL)
ENV={'HOME':str(ROOT/'local-home'),'PATH':str(ROOT/'bin')+':/run/current-system/sw/bin:/etc/profiles/per-user/tom/bin','LANG':'C.UTF-8','TERM':'xterm-kitty','VIMRUNTIME':str(RT),'XDG_RUNTIME_DIR':str(ROOT/'seat1/run'),'XDG_CONFIG_HOME':str(ROOT/'local-config'),'XDG_DATA_HOME':str(ROOT/'local-data'),'XDG_STATE_HOME':str(ROOT/'local-state'),'XDG_CACHE_HOME':str(ROOT/'local-cache'),'PROBE_ROOT':str(ROOT),'PROBE_FILE':str(ROOT/'remote-cwd'/NAME)}

STATE_LUA="return {pid=vim.fn.getpid(),cwd=vim.fn.getcwd(),name=vim.api.nvim_buf_get_name(0),lines=vim.api.nvim_buf_get_lines(0,0,-1,true),modified=vim.bo.modified,active=vim.v.useractive,ui_count=#vim.api.nvim_list_uis(),server=vim.v.servername}"
def rpc(sock,code):
 expr="json_encode(luaeval('(function() "+code.replace("'","''")+" end)()'))"
 r=subprocess.run([str(BIN),'--server',sock,'--remote-expr',expr],env=ENV,cwd=ROOT,text=True,capture_output=True,timeout=8)
 assert r.returncode==0,(r.returncode,r.stdout,r.stderr)
 return json.loads(r.stdout)
def start_ui(round,newrun=False,badversion=False):
 master,slave=pty.openpty();fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',40,120,800,600))
 env=dict(ENV,PROBE_ROUND=str(round))
 if newrun:env['XDG_RUNTIME_DIR']=str(ROOT/'seat2/run')
 if badversion:env['PROBE_BAD_VERSION']='1';env['XDG_RUNTIME_DIR']=str(ROOT/'seat3/run')
 p=subprocess.Popen([str(ROOT/'bin/nvim'),'-u','NONE','-i','NONE','-c','luafile '+str(ROOT/'connect.lua')],env=env,cwd=ROOT,stdin=slave,stdout=slave,stderr=slave,start_new_session=True);os.close(slave)
 return {'p':p,'fd':master,'out':bytearray(),'confirmed':False,'round':round}
def pump(ui,dt=.1):
 fd=ui['fd']
 if not select.select([fd],[],[],dt)[0]:return
 try:c=os.read(fd,65536)
 except OSError:return
 ui['out'].extend(c)
 if b'\x1b[c' in c:os.write(fd,b'\x1b[?62;1;2;6;9;15;18;22c')
 if b'\x1b[6n' in c:os.write(fd,b'\x1b[1;1R')
 if b'\x1b]11;?' in c:os.write(fd,b'\x1b]11;rgb:0000/0000/0000\x1b\\')
 if b'Connect to ssh://nas' in ui['out'] and not ui['confirmed']:
  os.write(fd,b'y');ui['confirmed']=True
def wait_file(ui,name,seconds=30):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  pump(ui)
  if (ROOT/name).exists():return json.loads((ROOT/name).read_text())
  if ui['p'].poll() is not None:break
 raise AssertionError(('timeout',name,bytes(ui['out'][-2500:])))
def wait_exit(ui,seconds=5):
 end=time.monotonic()+seconds
 while time.monotonic()<end and ui['p'].poll() is None:pump(ui)
 assert ui['p'].poll() is not None,'UI did not detach'
def save(ui):(ROOT/('terminal-'+str(ui['round'])+'.bin')).write_bytes(ui['out'])
print('ROOT='+str(ROOT),flush=True)
uis=[]
oldsock=None
draftid=None
def state():
 return rpc(oldsock, "return {pid=vim.fn.getpid(),uis=#vim.api.nvim_list_uis(),active=vim.v.useractive,buffers=vim.tbl_map(function(b) return {id=b,name=vim.api.nvim_buf_get_name(b),lines=vim.api.nvim_buf_get_lines(b,0,-1,true),modified=vim.bo[b].modified,swap=vim.fn.swapname(b)} end,vim.tbl_filter(function(b) return vim.api.nvim_buf_is_loaded(b) and vim.bo[b].buftype=='' end,vim.api.nvim_list_bufs()))}")
def wait_state(ui,predicate,seconds=8):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  if ui:pump(ui,.03)
  x=state()
  if predicate(x):return x
  time.sleep(.02)
 raise AssertionError(('state condition timeout',x))
def filebuf(x):return next(b for b in x['buffers'] if b['name']==str(ROOT/'remote-cwd'/NAME))
def draftbuf(x):return next(b for b in x['buffers'] if b['id']==draftid)
def reconnect(round,newrun=False):
 marker='reconnected-'+str(round)+'.json'
 code="vim.api.nvim_create_autocmd('UIEnter',{once=true,callback=function() vim.schedule(function() vim.fn.writefile({vim.json.encode({pid=vim.fn.getpid()})},vim.env.PROBE_ROOT..'/"+marker+"') end) end}); return true"
 assert rpc(oldsock,code)
 ui=start_ui(round,newrun=newrun);uis.append(ui)
 proof=wait_file(ui,marker)
 assert proof['pid']==oldpid,proof
 return ui
try:
 ui=start_ui(1);uis.append(ui)
 fresh=wait_file(ui,'remote-1.json')
 oldsock=fresh['server'];oldpid=fresh['pid']
 assert fresh['copied_config'] and fresh['vim_did_enter']==1
 os.write(ui['fd'],b'iACKNOWLEDGED-\x1b')
 acknowledged=wait_state(ui,lambda x:filebuf(x)['lines']==['ACKNOWLEDGED-REMOTE ORIGINAL'])
 assert filebuf(acknowledged)['modified'] and acknowledged['active']>0

 provider=rpc(oldsock, "return {name=vim.g.clipboard and vim.g.clipboard.name,clipboard=vim.o.clipboard,appname=vim.env.NVIM_APPNAME,ssh_tty=vim.env.SSH_TTY,herdr=vim.env.HERDR_ENV}")
 assert provider['name']=='osc52-copy-only' and provider['clipboard']=='unnamedplus' and provider['appname']=='nvim-remote',provider
 for _ in range(5):pump(ui,.04)
 copy_start=len(ui['out'])
 os.write(ui['fd'],b'yy')
 for _ in range(12):pump(ui,.04)
 yank_output=bytes(ui['out'][copy_start:])
 import base64
 expected_clip=base64.b64encode(b'ACKNOWLEDGED-REMOTE ORIGINAL\n')
 assert b'\x1b]52;c;'+expected_clip+b'\x1b\\' in yank_output,('missing real UI yank OSC52',yank_output)
 delete_start=len(ui['out'])
 os.write(ui['fd'],b'dd')
 wait_state(ui,lambda x:filebuf(x)['lines']==[''])
 for _ in range(5):pump(ui,.04)
 delete_output=bytes(ui['out'][delete_start:])
 assert b'\x1b]52;c;'+expected_clip+b'\x1b\\' in delete_output,('missing real UI delete OSC52',delete_output)
 paste_start=len(ui['out'])
 paste_time=time.monotonic()
 os.write(ui['fd'],b'p')
 after_cached_put=wait_state(ui,lambda x:'ACKNOWLEDGED-REMOTE ORIGINAL' in filebuf(x)['lines'])
 paste_ms=(time.monotonic()-paste_time)*1000
 for _ in range(5):pump(ui,.04)
 paste_output=bytes(ui['out'][paste_start:])
 assert b'\x1b]52;c;?' not in paste_output and b'\x1b]52;p;?' not in paste_output
 clipboard_proof={'after_cached_put':filebuf(after_cached_put)['lines'],'provider':provider,'yank_osc52_clipboard_write':True,'delete_osc52_clipboard_write':True,'text':'ACKNOWLEDGED-REMOTE ORIGINAL\n','cached_put_osc52_read_queries':0,'cached_put_observed_ms':paste_ms,'scope':'actual native RPC to raw PTY output, no real system clipboard or compositor'}
 print('CLIPBOARD='+json.dumps(clipboard_proof),flush=True)
 if filebuf(after_cached_put)['lines']==['', 'ACKNOWLEDGED-REMOTE ORIGINAL']:
  os.write(ui['fd'],b'gg"_dd')
  wait_state(ui,lambda x:filebuf(x)['lines']==['ACKNOWLEDGED-REMOTE ORIGINAL'])
 # Real keyboard input creates an unnamed draft beside the unsaved named file.
 os.write(ui['fd'],b':enew\riUNNAMED-DRAFT\x1b')
 with_draft=wait_state(ui,lambda x:any(b['name']=='' and b['lines']==['UNNAMED-DRAFT'] and b['modified'] for b in x['buffers']))
 draftid=next(b['id'] for b in with_draft['buffers'] if b['name']=='' and b['lines']==['UNNAMED-DRAFT'])
 print('DRAFT='+json.dumps(with_draft),flush=True)
 os.write(ui['fd'],b':buffer '+str(filebuf(with_draft)['id']).encode()+b'\r')
 for _ in range(5):pump(ui,.04)
 # Stall and recover the same connection: queued input may arrive after recovery.
 GATE.clear();time.sleep(.12)
 for _ in range(5):pump(ui,.04)
 short_start=len(ui['out'])
 short_echo=bool(termios.tcgetattr(ui['fd'])[3] & termios.ECHO)
 assert not short_echo
 stalled_before=state()
 os.write(ui['fd'],b'IRESUMED-\x1b')
 for _ in range(10):pump(ui,.04)
 during_short=state()
 short_screen=bytes(ui['out'][short_start:])
 assert b'RESUMED-' not in short_screen
 assert filebuf(during_short)['lines']==filebuf(stalled_before)['lines']
 GATE.set()
 resumed=wait_state(ui,lambda x:filebuf(x)['lines']==['RESUMED-ACKNOWLEDGED-REMOTE ORIGINAL'])
 print('RESUMED='+json.dumps(resumed),flush=True)
 assert resumed['pid']==oldpid and draftbuf(resumed)['lines']==['UNNAMED-DRAFT']
 # Stall, type, then kill the private SSH master before those bytes reach the remote.
 GATE.clear();time.sleep(.12)
 for _ in range(5):pump(ui,.04)
 lost_start=len(ui['out'])
 lost_echo=bool(termios.tcgetattr(ui['fd'])[3] & termios.ECHO)
 assert not lost_echo
 durable=state()
 os.write(ui['fd'],b'IUNACKNOWLEDGED-\x1b')
 for _ in range(10):pump(ui,.04)
 unacknowledged=state()
 lost_screen=bytes(ui['out'][lost_start:])
 assert b'UNACKNOWLEDGED-' not in lost_screen
 assert filebuf(unacknowledged)['lines']==filebuf(durable)['lines']
 controls=list((ROOT/'local-cache/nvim/ssh').glob('mux_*'))
 assert len(controls)==1,controls
 check=subprocess.run([str(ROOT/'bin/ssh'),'-S',str(controls[0]),'-O','check','nas'],env=ENV,text=True,capture_output=True,check=True)
 master_pid=int(re.search(r'pid=(\d+)',check.stderr+check.stdout).group(1))
 assert Path('/proc/'+str(master_pid)+'/comm').read_text().strip()=='ssh'
 # Destroy both private proxy endpoints while gated, discarding queued network bytes.
 # Killing only the sender may still deliver its already-buffered TCP data.
 for peer in list(proxy_peers):
  try:peer.shutdown(socket.SHUT_RDWR)
  except OSError:pass
  try:peer.close()
  except OSError:pass
 os.kill(master_pid,signal.SIGKILL)
 GATE.set()
 wait_exit(ui,10)
 after_drop=wait_state(None,lambda x:x['uis']==0)
 print('AFTER_DROP='+json.dumps(after_drop),flush=True)
 assert after_drop['pid']==oldpid
 assert filebuf(after_drop)['lines']==filebuf(durable)['lines'] and filebuf(after_drop)['modified']
 assert draftbuf(after_drop)['lines']==['UNNAMED-DRAFT'] and draftbuf(after_drop)['modified']
 assert not any('UNACKNOWLEDGED' in line for b in after_drop['buffers'] for line in b['lines'])
 ui2=reconnect(2,newrun=True)
 after_reconnect=wait_state(ui2,lambda x:x['uis']==1)
 assert filebuf(after_reconnect)['lines']==filebuf(durable)['lines']
 assert draftbuf(after_reconnect)['lines']==['UNNAMED-DRAFT'] and draftbuf(after_reconnect)['modified']
 # A killed local UI is a second independent disconnect case.
 ui2['p'].kill();ui2['p'].wait(timeout=3)
 os.close(ui2['fd']);ui2['fd']=-1
 after_ui_kill=wait_state(None,lambda x:x['uis']==0)
 assert after_ui_kill['pid']==oldpid and filebuf(after_ui_kill)['modified'] and draftbuf(after_ui_kill)['modified']
 # Give the native local orphan/tunnel path a fresh UI in the original runtime.
 ui3=reconnect(3)
 final=wait_state(ui3,lambda x:x['uis']==1)
 assert filebuf(final)['lines']==filebuf(durable)['lines'] and draftbuf(final)['lines']==['UNNAMED-DRAFT']
 assert (ROOT/'remote-cwd'/NAME).read_text()=='REMOTE ORIGINAL\n'
 commands=[json.loads(line) for line in (ROOT/'client-commands.jsonl').read_text().splitlines()]
 assert commands and all(c['argv'][:2]==['kitten','ssh'] for c in commands)
 assert any('-G' in c['argv'] for c in commands) and any('-L' in c['argv'] for c in commands)
 receipt={'binary':str(BIN),'version':subprocess.check_output([str(BIN),'--version'],env=ENV,text=True).splitlines()[0],'kitten':str(KITTEN),'kitten_version':subprocess.check_output([str(KITTEN),'--version'],text=True).strip(),'fresh':fresh,'acknowledged':acknowledged,'with_unnamed_draft':with_draft,'during_short_blackhole':during_short,'after_short_recovery':resumed,'unacknowledged_input_not_received':unacknowledged,'after_ssh_master_kill':after_drop,'after_fresh_runtime_reconnect':after_reconnect,'after_local_ui_sigkill':after_ui_kill,'final':final,'clipboard_proof':clipboard_proof,'visible_input_contract':{'short_stall_tty_echo':short_echo,'short_stall_output_bytes':len(short_screen),'short_stall_typed_text_visible':b'RESUMED-' in short_screen,'destroyed_connection_tty_echo':lost_echo,'destroyed_connection_output_bytes':len(lost_screen),'destroyed_connection_typed_text_visible':b'UNACKNOWLEDGED-' in lost_screen},'source_file_unchanged':True,'client_commands':commands,'isolated':True,'network':'private actual loopback OpenSSH + actual Kitten SSH, gated TCP proxy; not physical WiFi/Tailscale','limits':'Only NAS-acknowledged edits are durable across connection destruction. Transient queued input may arrive when same connection resumes. Full managed plugin/graphics/desktop path not qualified.'}
 (ROOT/'results.json').write_text(json.dumps(receipt,indent=2)+'\n')
 print('RESULT='+json.dumps(receipt),flush=True)
 print('NATIVE_DISCONNECT_CONTRACT=PASS',flush=True)

finally:
 GATE.set()
 if oldsock:
  try:rpc(oldsock, "vim.schedule(function() vim.cmd('qall!') end); return true")
  except Exception:pass
 for ui in uis:
  save(ui)
  if ui['p'].poll() is None:
   ui['p'].terminate()
   try:ui['p'].wait(timeout=3)
   except subprocess.TimeoutExpired:ui['p'].kill();ui['p'].wait()
  if ui['fd']>=0:os.close(ui['fd'])
 SSHD.terminate();SSHD.wait(timeout=3);sshdlog.close()

 PROXY_STOP.set();listener.close()
 for p in proxy_peers:
  try:p.close()
  except OSError:pass
