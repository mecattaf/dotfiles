#!/usr/bin/env python3
"""Private native hc peer route, file lifetime and typing during upload."""
import base64, json, os, pathlib, pty, select, shlex, socket, statistics, subprocess, sys, tempfile, time, tty, threading

HC = '/etc/profiles/per-user/tom/bin/herdr-core'

if len(sys.argv) > 1 and sys.argv[1] == 'via':
    root = pathlib.Path(sys.argv[2])
    peer_env = json.loads((root / 'remote-env.json').read_text())
    proc = subprocess.Popen([HC, 'connect'], env=peer_env, stdin=subprocess.PIPE, stdout=sys.stdout.buffer, stderr=sys.stderr.buffer)
    try:
        while True:
            data = os.read(0, 4096)
            if not data:
                break
            proc.stdin.write(data)
            proc.stdin.flush()
            rate = int((root / 'rate').read_text())
            if rate:
                time.sleep(len(data) / rate)
    finally:
        proc.stdin.close()
        proc.wait()
    raise SystemExit(proc.returncode)

if len(sys.argv) > 1 and sys.argv[1] == 'worker':
    tty.setraw(0)
    os.write(1, b'FIXTURE_READY\r\n')
    pending = b''
    while True:
        data = os.read(0, 4096)
        if not data:
            break
        pending += data
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            os.write(1, b'ACK:' + line + b'\r\n')
    raise SystemExit(0)

assert pathlib.Path('/proc/1/comm').read_text().strip() == 'bwrap'
assert not pathlib.Path(f'/run/user/{os.getuid()}/systemd/private').exists()
ROOT = pathlib.Path(tempfile.mkdtemp(prefix='hc-put-', dir='/tmp'))
ME = str(pathlib.Path(__file__).resolve())
PYTHON = sys.executable
(ROOT / 'rate').write_text('0')
def environment(name):
    folder = ROOT / name
    for sub in ('home', 'run', 'state', 'config/herdr-core', 'cwd'):
        (folder / sub).mkdir(parents=True, mode=0o700, exist_ok=True)
    (folder / 'config/herdr-core/config.toml').write_text('notes = false\nheadless = "120x40"\nmachine_timeout = 10\n')
    env = {k:v for k,v in os.environ.items() if k in ('LANG','LOCALE_ARCHIVE','TERMINFO_DIRS','TZDIR')}
    env.update(HOME=str(folder/'home'), USER='tom', LOGNAME='tom', PATH='/run/current-system/sw/bin:/etc/profiles/per-user/tom/bin',
               XDG_RUNTIME_DIR=str(folder/'run'), XDG_STATE_HOME=str(folder/'state'), XDG_CONFIG_HOME=str(folder/'config'),
               HC_SESSION=name, HC_SETTLE_MS='0', TERM='xterm-kitty', TERM_PROGRAM='kitty', COLORTERM='truecolor',
               SHELL='/run/current-system/sw/bin/bash')
    return env
LOCAL, REMOTE = environment('local'), environment('remote')
(ROOT/'remote-env.json').write_text(json.dumps(REMOTE))
def command(env, args, timeout=30):
    p = subprocess.run([HC, '--json', *args], env=env, cwd=ROOT, capture_output=True, timeout=timeout)
    value = json.loads(p.stdout or b'null')
    if p.returncode:
        raise RuntimeError({'args':args, 'status':p.returncode, 'json':value, 'stderr':p.stderr.decode(errors='replace')})
    return value
def rpc(method, params):
    path = pathlib.Path(LOCAL['XDG_RUNTIME_DIR'])/'herdr-core/local.sock'
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(30); s.connect(str(path))
        s.sendall(json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params}).encode()+b'\n')
        out=b''
        while b'\n' not in out:
            chunk=s.recv(65536)
            if not chunk:raise EOFError('core closed RPC')
            out+=chunk
        return json.loads(out.split(b'\n',1)[0])
def receive(marker, timeout=5):
    received=b''; deadline=time.monotonic()+timeout
    while marker not in received:
        left=deadline-time.monotonic()
        if left <= 0:raise TimeoutError((marker, received[-100:]))
        if select.select([master],[],[],left)[0]:received+=os.read(master,65536)
    return received
def echoes(count, offset, process=None):
    results=[]; active=[]
    for i in range(count):
        nonce=f'Z{offset+i:06d}'.encode()
        active.append(process is not None and process.poll() is None)
        started=time.perf_counter_ns();os.write(master,nonce+b'\n');receive(b'ACK:'+nonce)
        results.append((time.perf_counter_ns()-started)/1e6)
        time.sleep(.025)
    return (results,active) if process is not None else results
def aggregate(samples):
    ordered=sorted(samples)
    return {'n':len(samples),'median_ms':statistics.median(samples),'p95_ms':ordered[min(len(ordered)-1,int(.95*len(ordered)))],'max_ms':max(samples),'samples_ms':samples}
results={'root':str(ROOT),'scope':'Private two-core native --via pipe; throttled client-to-peer bytes, no SSH/Wi-Fi/graphics. Not laptop latency.'}
attach=None
try:
    command(REMOTE,['server','start']);command(LOCAL,['server','start'])
    via=shlex.join([PYTHON,ME,'via',str(ROOT)])
    results['machine']=command(LOCAL,['machine','add','--via',via,'--name','peer'])
    run=rpc('terminal.run',{'on':'peer','argv':[PYTHON,ME,'worker'],'cwd':str(ROOT),'no_parent':True,'no_notify':True})
    assert 'result' in run,run
    address=run['result']['address']
    if not address.startswith('peer/'):address='peer/'+address
    master,slave=pty.openpty();tty.setraw(slave)
    attach=subprocess.Popen([HC,'attach',address],env=LOCAL,cwd=ROOT,stdin=slave,stdout=slave,stderr=slave)
    os.close(slave);receive(b'FIXTURE_READY')
    results['address']=address
    (ROOT/'rate').write_text('100000')
    results['baseline']=aggregate(echoes(30,0))
    data=bytes(range(256))*1024
    image=ROOT/'synthetic.bin';image.write_bytes(data)
    started=time.perf_counter()
    upload=subprocess.Popen([HC,'--json','put',address,str(image)],env=LOCAL,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    completed={}
    def observe_completion():
        upload.wait();completed['at']=time.perf_counter()
    monitor=threading.Thread(target=observe_completion);monitor.start()
    observed,active=echoes(100,1000,upload)
    results['during_upload']=aggregate([value for value,running in zip(observed,active) if running])
    results['whole_observation']=aggregate(observed)
    results['uploader_alive_at_sample_start']=active
    stdout,stderr=upload.communicate(timeout=30)
    monitor.join(timeout=3)
    assert upload.returncode==0,(upload.returncode,stderr)
    landed=json.loads(stdout);path=pathlib.Path(landed['path'])
    assert path.read_bytes()==data
    results['upload']={'result':landed,'elapsed_s':completed['at']-started,'wire_uplink_bytes_per_s':100000,'payload_bytes':len(data),
                       'file_mode':oct(path.stat().st_mode&0o777),'private_state_mode':oct((ROOT/'remote/state/herdr-core/remote').stat().st_mode&0o777)}
    results['after_upload']=aggregate(echoes(30,2000))
    attach.terminate();attach.wait(timeout=5);attach=None;os.close(master)
    assert path.exists()
    results['exists_after_detach']=True
    command(LOCAL,['kill',address]);command(LOCAL,['rm',address])
    results['deleted_after_record_removal']=not path.exists()
    assert results['deleted_after_record_removal']
    results['passed']=True
finally:
    if attach is not None:
        attach.terminate()
        try:attach.wait(timeout=3)
        except subprocess.TimeoutExpired:attach.kill();attach.wait()
    for env in (LOCAL,REMOTE):
        try:command(env,['server','stop'])
        except Exception as error:results.setdefault('cleanup_errors',[]).append(str(error))
    (ROOT/'result.json').write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps(results,indent=2))
