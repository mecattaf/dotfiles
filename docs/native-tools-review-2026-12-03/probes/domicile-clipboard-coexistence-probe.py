import os,sys,json,time,subprocess,tempfile,pathlib,signal,urllib.request,hashlib,sqlite3,zlib,struct,shutil
from cdp_rpc import CDP
P=pathlib.Path
BASE=P('/tmp/domicile-clipboard-coexistence-20261203')
OLD=P('/tmp/domicile-typing-20261203')
PACKAGE='/nix/store/7k90c0gjk2hwbafpl8hn5bjkma2pb87g-domicile-0.0.0'
DOM=PACKAGE+'/bin/domicile'
CV='/nix/store/zngnbc1lzzbanbd0khyxqyk9x4mi5hy2-clipvault-linked-sqlite-proof-1.3.0/bin/clipvault'
RSYNC='/nix/store/ffhy6snfvmn0j5bcp068l0m5pcjnyjvh-sqlite-rsync-3.53.3/bin/sqlite3_rsync'
COPY='/run/current-system/sw/bin/wl-copy';PASTE='/run/current-system/sw/bin/wl-paste'
BASE.mkdir(exist_ok=True)
if '--inner' not in sys.argv:
    root=P(tempfile.mkdtemp(prefix='run-',dir=BASE))
    env=dict(os.environ)
    for key in list(env):
        if key.startswith(('DOMICILE_','HC_','CLAUDE_','CODEX_','DSH_','AGENCY_')) or key in ['DISPLAY','WAYLAND_DISPLAY','DBUS_SESSION_BUS_ADDRESS','SSH_AUTH_SOCK','VK_DRIVER_FILES','VK_ICD_FILENAMES','LIBGL_ALWAYS_SOFTWARE','MESA_LOADER_DRIVER_OVERRIDE'] or key.endswith(('_TOKEN','_API_KEY')):env.pop(key,None)
    for name in ['home','cache','config','state','data']:(root/name).mkdir()
    env.update(HOME=str(root/'home'),XDG_CACHE_HOME=str(root/'cache'),XDG_CONFIG_HOME=str(root/'config'),XDG_STATE_HOME=str(root/'state'),XDG_DATA_HOME=str(root/'data'),XDG_DATA_DIRS=str(root/'data')+':'+PACKAGE+'/share:/run/opengl-driver/share',XDG_CONFIG_DIRS=str(OLD/'assets/empty-config'),FONTCONFIG_FILE=str(OLD/'assets/fontconfig.conf'),FONTCONFIG_PATH=str(OLD/'assets/empty-config'),LANG='C.UTF-8',LC_ALL='C.UTF-8',TZ='UTC',DBUS_SYSTEM_BUS_ADDRESS='unix:path='+str(root/'no-system-bus'),PULSE_SERVER='unix:'+os.environ['XDG_RUNTIME_DIR']+'/no-pulse',PIPEWIRE_REMOTE='no-pipewire',VK_DRIVER_FILES='/run/opengl-driver/share/vulkan/icd.d/radeon_icd.x86_64.json')
    print('ROOT',root,flush=True)
    with (root/'dbus.log').open('w') as stream:
        result=subprocess.run(['/nix/store/zxa3zcxg8r9850mii1ahxwdxj9f99401-dbus-1.16.2/bin/dbus-run-session','--config-file='+str(OLD/'assets/session-bus.conf'),'--',sys.executable,__file__,'--inner',str(root)],env=env,stderr=stream)
    print('EXIT',result.returncode,root,flush=True)
    sys.exit(result.returncode)

root=P(sys.argv[-1]);env=dict(os.environ);children=[];logs=[];cdp=None;os.umask(0o077)
assert P('/proc/1/comm').read_text().strip()=='bwrap'
assert not P('/run/user/1000/systemd/private').exists()
assert not list(P('/dev/dri').glob('card*'))
report={'root':str(root),'isolated':True,'package':PACKAGE,'clipvault':CV,'cases':{},'limits':'Inner native Wayland clipboard + public Domicile history SDK + local native database replica only; not a physical Zenbook, browser clipboard, NAS network transfer or picker integration qualification.'}
def save(name,value):(root/name).write_text(json.dumps(value,indent=2)+'\n')
def spawn(args,name,chosen=None,input_data=None):
    stream=(root/name).open('wb');logs.append(stream)
    proc=subprocess.Popen(args,env=chosen or env,stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,stdout=stream,stderr=stream,start_new_session=True)
    children.append(proc)
    if input_data is not None:proc.stdin.write(input_data);proc.stdin.close()
    return proc
def cli(*args,timeout=10):return subprocess.check_output([DOM,*args],env=env,text=True,stderr=subprocess.STDOUT,timeout=timeout)
def wait_until(fn,timeout=8):
    deadline=time.monotonic()+timeout;last=None
    while time.monotonic()<deadline:
        try:
            last=fn()
            if last:return last
        except (OSError,ValueError,sqlite3.Error,subprocess.SubprocessError):pass
        time.sleep(.05)
    raise RuntimeError('condition timeout; last='+repr(last))
def evaluate(expr):
    value=cdp.call('Runtime.evaluate',{'expression':expr,'returnByValue':True,'awaitPromise':True})
    if 'exceptionDetails' in value:raise RuntimeError(value['exceptionDetails'])
    return value.get('result',{}).get('value')
def entries():return json.loads(evaluate('JSON.stringify(globalThis.__clipboardProbe.entries)'))
def dbrows(path):
    if not path.exists():return []
    connection=sqlite3.connect(path,timeout=2)
    try:
        table=next(name for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'") if 'content' in [v[1] for v in connection.execute('PRAGMA table_info('+name+')')])
        return [(ident,bytes(data)) for ident,data in connection.execute('SELECT id,content FROM '+table+' ORDER BY id')]
    finally:connection.close()
def get_selection(mime):return subprocess.run([PASTE,'--no-newline','--type',mime],env=seat,capture_output=True,timeout=4)
def exact_selection(data,mime):
    p=get_selection(mime)
    return p.returncode==0 and p.stdout==data
def restored(ident,data,mime):
    evaluate('globalThis.__clipboardProbe.copy('+str(ident)+')')
    wait_until(lambda:exact_selection(data,mime))
def end_owned(proc):
    if proc.poll() is None:proc.terminate();proc.wait(timeout=5)
def new_copy(data,mime,name):return spawn([COPY,'--foreground','--type',mime],name,seat,data)
def find_native(preview):return next((row for row in entries() if preview in row['preview']),None)
def match_payload(data):return next((ident for ident,raw in dbrows(database) if raw==data),None)
def exact_cli(data):
    ident=wait_until(lambda:match_payload(data))
    p=subprocess.run([CV,'--database',str(database),'get',str(ident)],env=seat,capture_output=True,timeout=8,check=True)
    if p.stdout!=data:raise RuntimeError('Clipvault byte mismatch')
    return {'id':ident,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'exact_cli_roundtrip':True}
try:
    config_dir=BASE/'configs'/root.name;config_dir.mkdir(parents=True)
    config=config_dir/'domicile.tsx'
    config.write_text('import {runManganese} from "@domicile-desktop/manganese";\nexport {options} from "@domicile-desktop/manganese";\nconst base=runManganese({wallpapers:{dark:["'+str(OLD/'assets/wallpaper.png')+'"],light:["'+str(OLD/'assets/wallpaper.png')+'"]}});\nexport const Shell=(root,desktop)=>{globalThis.__clipboardProbe=desktop.clipboard;return base(root,desktop);};\nexport const theme={mode:"dark",reduced_motion:true,font_name:"DejaVu Sans 11",monospace_font_name:"DejaVu Sans Mono 11"};\nexport const shell_options={font:"Inter",brightness:{automatic:false},nightLight:{schedule:"off"},wallpaper:{rotate:false},effects:{windows:false}};\nexport const startup={commands:[]};\n')
    report['version']=cli('--version')
    weston=spawn(['/nix/store/w71g5spcsr3llv8byjjsp7b5yjs0dg9j-weston-16.0.0/bin/weston','--backend=headless','--renderer=gl','--shell=kiosk','--no-config','--idle-time=0','--socket=wayland-clipboard-test','--width=1440','--height=900','--scale=1','--refresh-rate=60000','--fake-seat','--log='+str(root/'weston.log')],'weston-stdio.log')
    wait_until(lambda:(P(env['XDG_RUNTIME_DIR'])/'wayland-clipboard-test').exists(),15)
    env.update(WAYLAND_DISPLAY='wayland-clipboard-test',OZONE='wayland',DOMICILE_ENGINE_ARGS='--remote-debugging-port=0 --remote-debugging-address=127.0.0.1',RUST_LOG='info')
    desktop=spawn([DOM,'--config',str(config)],'domicile.log')
    def ready():
        if desktop.poll() is not None:raise RuntimeError('Domicile exited')
        sockets=list(P(env['XDG_RUNTIME_DIR']).glob('domicile-ipc.*.sock'))
        if len(sockets)==1:env['DOMICILE_SOCK']=str(sockets[0])
        state=json.loads(cli('status','--json',timeout=2))
        return state if '/splash/' not in state.get('shell','') else None
    report['status']=wait_until(ready,60)
    portlines=wait_until(lambda:(root/'state/domicile/profile/DevToolsActivePort').read_text().splitlines())
    targets=json.load(urllib.request.urlopen('http://127.0.0.1:'+portlines[0]+'/json/list'))
    target=next(t for t in targets if t.get('type')=='page' and t.get('url','').startswith('domicile://shell/'))
    cdp=CDP(target['webSocketDebuggerUrl'])
    wait_until(lambda:evaluate('Boolean(globalThis.__clipboardProbe)'))
    cli('exec',sys.executable,str(BASE/'domicile-clipboard-env.py'),str(root/'inner-env.json'))
    wait_until(lambda:(root/'inner-env.json').exists())
    seat=json.loads((root/'inner-env.json').read_text())
    if seat.get('WAYLAND_DISPLAY')==env['WAYLAND_DISPLAY']:raise RuntimeError('Native exec did not enter inner Wayland compositor')
    report['inner_wayland_display']=seat.get('WAYLAND_DISPLAY');report['outer_wayland_display']=env['WAYLAND_DISPLAY'];report['inner_dom_socket']=env['DOMICILE_SOCK']
    database=root/'history.db';replica=root/'nas-like-replica.db'
    watch=spawn([PASTE,'--watch',CV,'--database',str(database),'store','--max-entries','0','--max-entry-age','0s','--max-entry-length','33554432'],'clipvault-watch.log',seat)
    time.sleep(.3)
    if watch.poll() is not None:raise RuntimeError('wl-paste watcher exited: '+(root/'clipvault-watch.log').read_text())
    alpha=b'COEXIST-ALPHA unique synthetic text\nsecond line\n'
    source_a=new_copy(alpha,'text/plain;charset=utf-8','source-a.log')
    wait_until(lambda:exact_selection(alpha,'text/plain;charset=utf-8'))
    report['cases']['text_capture']=exact_cli(alpha)
    row_a=wait_until(lambda:find_native('COEXIST-ALPHA'));id_a=row_a['id'];report['cases']['text_capture']['native_entry']=row_a
    end_owned(source_a);time.sleep(.2)
    after=get_selection('text/plain;charset=utf-8')
    report['cases']['source_exit_before_restore']={'source_exit':source_a.returncode,'read_exit':after.returncode,'selection_still_alpha':after.stdout==alpha,'read_bytes':len(after.stdout),'stderr':after.stderr.decode(errors='replace'),'history_payload_still_retained':match_payload(alpha) is not None}
    restored(id_a,alpha,'text/plain;charset=utf-8')
    report['cases']['native_history_restore_after_source_exit']={'source_alive':source_a.poll() is None,'read_exact':True,'native_entries':entries()}
    def chunk(kind,data):return struct.pack('!I',len(data))+kind+data+struct.pack('!I',zlib.crc32(kind+data)&0xffffffff)
    png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!IIBBBBB',4,4,8,6,0,0,0))+chunk(b'IDAT',zlib.compress((b'\x00'+bytes([218,119,86,255])*4)*4))+chunk(b'IEND',b'')
    source_b=new_copy(png,'image/png','source-b.log');wait_until(lambda:exact_selection(png,'image/png'))
    report['cases']['png_capture']=exact_cli(png)
    row_b=wait_until(lambda:next((row for row in entries() if row['image']),None));id_b=row_b['id'];report['cases']['png_capture']['native_entry']=row_b
    end_owned(source_b);restored(id_b,png,'image/png')
    report['cases']['native_png_restore_after_source_exit']={'source_alive':source_b.poll() is None,'read_exact':True}
    active=b'ACTIVE-SELECTION-MUST-NOT-BE-SYNCED\n'
    source_c=new_copy(active,'text/plain;charset=utf-8','source-c.log');wait_until(lambda:exact_selection(active,'text/plain;charset=utf-8'));exact_cli(active)
    before_entries=entries()
    seeded=subprocess.run([CV,'--database',str(replica),'store','--max-entries','0','--max-entry-age','0s'],input=b'NAS-ONLY-HISTORY-SENTINEL',env=seat,capture_output=True,timeout=8,check=True)
    before_sync=exact_selection(active,'text/plain;charset=utf-8')
    copied=subprocess.run([RSYNC,str(database),str(replica),'-v'],env=seat,capture_output=True,timeout=15,check=True)
    if dbrows(database)!=dbrows(replica):raise RuntimeError('Replica bytes differ')
    after_sync=exact_selection(active,'text/plain;charset=utf-8')
    after_entries=entries()
    if not (before_sync and after_sync and before_entries==after_entries):raise RuntimeError('Database operation changed active selection/history')
    report['cases']['database_replication_does_not_replace_selection']={'active_before':before_sync,'active_after':after_sync,'native_history_unchanged':before_entries==after_entries,'replica_exact_entries':len(dbrows(replica)),'sqlite_rsync_stdout':copied.stdout.decode(),'sqlite_rsync_stderr':copied.stderr.decode()}
    end_owned(watch);old_rows=dbrows(database)
    without=b'NORMAL-DOMICILE-WITHOUT-CLIPVAULT\n';source_d=new_copy(without,'text/plain;charset=utf-8','source-d.log');wait_until(lambda:exact_selection(without,'text/plain;charset=utf-8'))
    wait_until(lambda:find_native('NORMAL-DOMICILE-WITHOUT-CLIPVAULT'))
    time.sleep(.2)
    if dbrows(database)!=old_rows:raise RuntimeError('Database changed with watcher stopped')
    restored(id_a,alpha,'text/plain;charset=utf-8')
    report['cases']['native_clipboard_without_history_watcher']={'current_copy_exact':True,'native_history_updates':True,'archive_unchanged':True,'older_native_restore_exact':True}
    report['watcher_exit']=watch.returncode;report['database_mode']=oct(database.stat().st_mode&0o777);report['passed']=True
    save('result.json',report)
    print(json.dumps(report,indent=2),flush=True)
except Exception as error:
    report['passed']=False;report['error']=repr(error);save('result.json',report);print('FAILURE',repr(error),flush=True);raise
finally:
    if cdp is not None:cdp.close()
    for process in reversed(children):
        if process.poll() is None:
            try:os.killpg(process.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                print('OWNED_SIGKILL',process.pid,flush=True);os.killpg(process.pid,signal.SIGKILL);process.wait()
    for stream in logs:stream.close()
    print('ARTIFACTS',root,flush=True)
