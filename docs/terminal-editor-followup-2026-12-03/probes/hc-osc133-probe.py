import os, sys, pathlib, tempfile, subprocess, json, pty, time, select, fcntl, termios, struct, signal, re

P = pathlib.Path
assert P('/proc/1/comm').read_text().strip() == 'bwrap', 'runtime-test required'
base = P('/tmp/dotfiles-followup-20261203')
base.mkdir(exist_ok=True)
root = P(tempfile.mkdtemp(prefix='osc133-', dir=base))
for name in ['home', 'run', 'state', 'config/fish', 'config/herdr-core']:
    (root/name).mkdir(parents=True, mode=0o700, exist_ok=True)
(root/'config/fish/config.fish').write_text('set -g fish_greeting\n')
(root/'config/herdr-core/config.toml').write_text('notes=false\nheadless="120x40"\nhistory_mb=4\n')
hc = '/etc/profiles/per-user/tom/bin/herdr-core'
fish = sys.argv[1] if len(sys.argv)>1 else '/run/current-system/sw/bin/fish'
env = {k:v for k,v in os.environ.items() if k in ['PATH','USER','LOGNAME','LANG','LC_ALL','TERMINFO','TERMINFO_DIRS','LOCALE_ARCHIVE','XDG_DATA_DIRS']}
env.update(HOME=str(root/'home'), XDG_RUNTIME_DIR=str(root/'run'), XDG_CONFIG_HOME=str(root/'config'), XDG_STATE_HOME=str(root/'state'), TERM='xterm-kitty', TERM_PROGRAM='kitty', TERM_PROGRAM_VERSION='0.50.0', COLORTERM='truecolor', HC_SESSION='osc133')
log = (root/'core.log').open('wb')
sessions = []

def cli(*args):
    return json.loads(subprocess.check_output([hc,'--json',*args],env=env,stderr=log,text=True,timeout=12))

def start(argv):
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(argv[0], argv, env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH',40,120,0,0))
    sessions.append((pid,fd))
    return pid,fd

def read_for(fd, seconds=0.8):
    out = bytearray(); deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if not select.select([fd],[],[],max(0,deadline-time.monotonic()))[0]: break
        try: chunk=os.read(fd,65536)
        except OSError: break
        if not chunk:break
        out.extend(chunk)
    return bytes(out)

def stop_session(item):
    pid,fd=item
    try:os.close(fd)
    except OSError:pass
    for _ in range(50):
        if os.waitpid(pid,os.WNOHANG)[0]:return
        time.sleep(.02)
    os.kill(pid,signal.SIGTERM);os.waitpid(pid,0)

def facts(blob):
    osc=re.findall(rb'\x1b\](133;[^\x07\x1b]*|7;[^\x07\x1b]*)(?:\x07|\x1b\\)',blob)
    return {'bytes':len(blob),'osc':[x.decode('utf8','replace') for x in osc], 'counts':{x:len(re.findall(rb'\x1b\]133;'+x.encode()+rb'(?:;|\x07|\x1b)',blob)) for x in 'ABCD'},'osc7':len(re.findall(rb'\x1b\]7;',blob))}

result={'root':str(root),'fish_binary':fish,'fish':subprocess.check_output([fish,'--version'],text=True).strip(),'hc':subprocess.check_output([hc,'--version'],text=True).strip(),'KITTY_SHELL_INTEGRATION':False,'KITTY_FISH_XDG_DATA_DIR':False}
try:
    cli('server','start')
    created=cli('run','--bg','--name','markers','--cwd',str(root),'--',fish,'--interactive')
    (root/'created.json').write_text(json.dumps(created))
    address=created.get('address') or created.get('terminal',{}).get('address')
    assert address,created
    time.sleep(.5)
    attached=start([hc,'attach',address])
    initial=read_for(attached[1],1.2);(root/'attach-paint.bin').write_bytes(initial);result['initial_paint']=facts(initial)
    os.write(attached[1],b"printf 'HC_LIVE_PROBE_OUTPUT\\n'\n")
    live=read_for(attached[1],1.2);(root/'hc-live.bin').write_bytes(live);result['hc_live']=facts(live)
    os.write(attached[1],b'\x1c');read_for(attached[1],.2);stop_session(attached);sessions.remove(attached)
    again=start([hc,'attach',address]);paint=read_for(again[1],1.2);(root/'reattach-paint.bin').write_bytes(paint);result['reattach_paint']=facts(paint)
    os.write(again[1],b"printf 'HC_AFTER_REATTACH_OUTPUT\\n'\n")
    live2=read_for(again[1],1.2);(root/'hc-live-after-reattach.bin').write_bytes(live2);result['hc_live_after_reattach']=facts(live2)
    assert b'HC_LIVE_PROBE_OUTPUT' in live and b'HC_AFTER_REATTACH_OUTPUT' in live2
    assert all(result['hc_live']['counts'][x]>=1 for x in 'ABCD')
    assert all(result['hc_live_after_reattach']['counts'][x]>=1 for x in 'ABCD')
    assert all(result['initial_paint']['counts'][x]==0 for x in 'ABCD')
    assert all(result['reattach_paint']['counts'][x]==0 for x in 'ABCD')
    result['checks_passed']=True
finally:
    for item in sessions:
        try:stop_session(item)
        except Exception as exc:print('SESSION_CLEANUP',repr(exc),flush=True)
    try:cli('server','stop')
    except Exception as exc:print('CORE_STOP',repr(exc),flush=True)
    log.close()
    (root/'result.json').write_text(json.dumps(result,indent=2));(base/'hc-osc133-results.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2),flush=True)
