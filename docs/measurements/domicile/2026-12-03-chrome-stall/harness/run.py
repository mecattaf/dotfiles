import json,os,signal,subprocess,sys,tempfile,time,re,hashlib,urllib.request,base64,threading
from cdp_rpc import CDP
from pathlib import Path
BASE=Path(__file__).resolve().parent
LABEL=os.environ.get('BENCH_LABEL','stall1')
assert re.fullmatch(r'[A-Za-z0-9._-]{1,30}',LABEL)
WESTON=os.environ.get('WESTON_BIN','/nix/store/w71g5spcsr3llv8byjjsp7b5yjs0dg9j-weston-16.0.0/bin/weston')
VULKAN=os.environ.get('VULKANINFO_BIN','/nix/store/awmp4y0sjsb2n226cp6n862w9qasyr7z-vulkan-tools-1.4.363.0/bin/vulkaninfo')
DOMICILE=os.environ.get('DOMICILE_BIN','/nix/store/7k90c0gjk2hwbafpl8hn5bjkma2pb87g-domicile-0.0.0/bin/domicile')
CONFIG=os.environ.get('TEST_CONFIG',str(BASE/'assets/domicile.tsx'))
KITTY='/nix/store/5z9slbjj2rmzn6k43zr3nhz9bfbv59wp-kitty-0.50.0/bin/kitty'
os.umask(0o077)
if '--inner' not in sys.argv and os.environ.get('TEST_RUN_LOG'):
 fd=os.open(os.environ['TEST_RUN_LOG'],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.dup2(fd,1);os.dup2(fd,2);os.close(fd)
if '--inner' not in sys.argv:
 root=Path(tempfile.mkdtemp(prefix=LABEL+'-gl60-',dir=BASE))
 (root/'executed-run.py').write_text(Path(__file__).read_text())
 env=os.environ.copy()
 for key in list(env):
  if key.startswith('DOMICILE_') or key in ['DISPLAY','WAYLAND_DISPLAY','SWAYSOCK','I3SOCK','XDG_VTNR','XDG_SESSION_ID','XDG_SESSION_TYPE','XDG_CURRENT_DESKTOP','XDG_SESSION_DESKTOP','DBUS_SESSION_BUS_ADDRESS','SSH_AUTH_SOCK','LIBGL_ALWAYS_SOFTWARE','MESA_LOADER_DRIVER_OVERRIDE','VK_DRIVER_FILES','VK_ICD_FILENAMES','PIPEWIRE_REMOTE','PIPEWIRE_RUNTIME_DIR','PULSE_SERVER']:env.pop(key,None)
 for name in ['home','cache','config','state','data']:(root/name).mkdir()
 env.update(HOME=str(root/'home'),XDG_CACHE_HOME=str(root/'cache'),XDG_CONFIG_HOME=str(root/'config'),XDG_STATE_HOME=str(root/'state'),XDG_DATA_HOME=str(root/'data'),XDG_DATA_DIRS=str(root/'data')+':/nix/store/7k90c0gjk2hwbafpl8hn5bjkma2pb87g-domicile-0.0.0/share:/run/opengl-driver/share',DBUS_SYSTEM_BUS_ADDRESS='unix:path='+str(root/'no-system-bus'))
 env.update(XDG_CONFIG_DIRS=str(BASE/'assets/empty-config'),FONTCONFIG_FILE='/etc/fonts/fonts.conf',FONTCONFIG_PATH='/etc/fonts',LANG='C.UTF-8',LC_ALL='C.UTF-8',TZ='UTC',PULSE_SERVER='unix:'+env['XDG_RUNTIME_DIR']+'/no-pulse',PIPEWIRE_RUNTIME_DIR=env['XDG_RUNTIME_DIR']+'/no-pipewire',PIPEWIRE_REMOTE='no-pipewire')
 env['DBUS_SYSTEM_BUS_ADDRESS']='unix:path='+env['XDG_RUNTIME_DIR']+'/no-system-bus'
 driver=Path('/sys/class/drm/renderD128/device/driver').resolve().name
 assert driver in ['amdgpu','i915','xe'],driver
 pattern='*radeon*.json' if driver=='amdgpu' else 'intel_icd*.json'
 icds=list(Path('/run/opengl-driver/share/vulkan/icd.d').glob(pattern))
 if len(icds)==1:env['VK_DRIVER_FILES']=str(icds[0])
 apps=root/'data/applications';apps.mkdir()
 for i in range(30):(apps/f'owned-fixture-{i:02}.desktop').write_text(f'[Desktop Entry]\nType=Application\nName=Owned synthetic app {i:02}\nExec=/run/current-system/sw/bin/true\nIcon={BASE}/assets/icon.png\nTerminal=false\n')
 print('PRIVATE_RUN',root,flush=True)
 with (root/'private-dbus.log').open('w') as buslog:result=subprocess.run([os.environ.get('DBUS_RUN_SESSION_BIN','/nix/store/zxa3zcxg8r9850mii1ahxwdxj9f99401-dbus-1.16.2/bin/dbus-run-session'),'--config-file='+str(BASE/'assets/session-bus.conf'),'--',sys.executable,__file__,'--inner',str(root)],env=env,stderr=buslog)
 print('PRIVATE_DBUS_LOG',root/'private-dbus.log',flush=True)
 raise SystemExit(result.returncode)
root=Path(sys.argv[-1]);env=os.environ.copy();children=[];logs=[];actions=[]
# runtime-test --allow-gpu exposes KFD; this rendering-only test never opens it.
assert Path('/proc/1').exists()
assert not list(Path('/dev/dri').glob('card*'))
assert [p.name for p in Path('/dev/dri').glob('renderD*')]==['renderD128']
assert Path(env['HOME']).is_relative_to(root)
def save(name,value):(root/name).write_text(json.dumps(value,indent=2)+'\n')
def cli(*args,timeout=8):return subprocess.check_output([DOMICILE,*args],env=env,text=True,stderr=subprocess.STDOUT,timeout=timeout)
def spawn(args,name):
 f=(root/name).open('w');logs.append(f)
 p=subprocess.Popen(args,env=env,stdout=f,stderr=f,start_new_session=True);children.append(p);return p

def gpu_evidence():
 result=[]
 for proc in Path('/proc').iterdir():
  if not proc.name.isdigit():continue
  try:
   exe=str((proc/'exe').resolve());cmd=(proc/'cmdline').read_bytes().decode(errors='replace').split('\0')
   if not(exe.endswith('/weston') or 'domicile-compositor' in exe or any('--type=gpu-process' in part for part in cmd)):continue
   fds=[]
   for fd in (proc/'fd').iterdir():
    try:
     target=os.readlink(fd)
     if target=='/dev/dri/renderD128':
      info=(proc/'fdinfo'/fd.name).read_text()
      fds.append({'fd':int(fd.name),'device':target,'drm_fields':[s for s in info.splitlines() if s.startswith('drm-')]})
    except (FileNotFoundError,PermissionError):pass
   result.append({'pid':int(proc.name),'exe':exe,'engine_gpu_process':any('--type=gpu-process' in part for part in cmd),'render_fds':fds,'disabled_gpu':'--disable-gpu' in cmd})
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
 return result
failure=None
context={'driver':Path('/sys/class/drm/renderD128/device/driver').resolve().name,'memory':[s for s in Path('/proc/meminfo').read_text().splitlines() if s.startswith(('MemAvailable:','SwapFree:','SwapTotal:'))],'cpu_epp':sorted(set(p.read_text().strip() for p in Path('/sys/devices/system/cpu/cpufreq').glob('policy*/energy_performance_preference'))),'cpu_governors':sorted(set(p.read_text().strip() for p in Path('/sys/devices/system/cpu/cpufreq').glob('policy*/scaling_governor'))),'power_supplies':{p.name:{f:(p/f).read_text().strip() for f in ['type','online','status'] if (p/f).is_file()} for p in Path('/sys/class/power_supply').iterdir()},'gpu_busy_before':[]}
for i in range(3):
 p=Path('/sys/class/drm/renderD128/device/gpu_busy_percent');context['gpu_busy_before'].append(p.read_text().strip() if p.exists() else None);time.sleep(.2)
save('host-context.json',context)
try:
 probe=subprocess.run([VULKAN,'--summary'],env=env,capture_output=True,text=True,timeout=30)
 (root/'vulkan-summary.txt').write_text(probe.stdout+probe.stderr)
 print('VULKAN_PROBE_EXIT',probe.returncode,flush=True)
 print('\n'.join(s for s in probe.stdout.splitlines() if any(k in s for k in ['deviceName','deviceType','vendorID','driverName','driverInfo'])),flush=True)
 weston=spawn([WESTON,'--backend=headless','--renderer=gl','--shell=kiosk','--no-config','--idle-time=0','--socket=wayland-amd','--width='+os.environ.get('TEST_WIDTH','1440'),'--height='+os.environ.get('TEST_HEIGHT','900'),'--scale='+os.environ.get('TEST_SCALE','1'),'--refresh-rate=60000','--fake-seat','--log='+str(root/'weston.log')],'weston-stdio.txt')
 socket=Path(env['XDG_RUNTIME_DIR'])/'wayland-amd'
 deadline=time.monotonic()+15
 while not socket.exists():
  if weston.poll() is not None:raise RuntimeError('Weston exited before its socket was ready')
  if time.monotonic()>deadline:raise RuntimeError('Weston socket timeout')
  time.sleep(.1)
 print('WESTON_READY',flush=True)
 env.update(WAYLAND_DISPLAY='wayland-amd',OZONE='wayland',DOMICILE_ENGINE_ARGS='--remote-debugging-port=0 --remote-debugging-address=127.0.0.1')
 env['RUST_LOG']=os.environ.get('TEST_RUST_LOG','info')
 desktop=spawn([DOMICILE,'--config',CONFIG],'domicile.log')
 deadline=time.monotonic()+40;status=None
 while time.monotonic()<deadline:
  if desktop.poll() is not None:raise RuntimeError('Domicile exited before ready')
  try:
   value=json.loads(cli('status','--json',timeout=2))
   if '/splash/' not in value.get('shell',''):status=value;break
  except (subprocess.CalledProcessError,subprocess.TimeoutExpired,json.JSONDecodeError):pass
  time.sleep(.4)
 if status is None:raise RuntimeError('Domicile built shell timeout')
 save('status.json',status);print('NESTED_DOMICILE_READY',flush=True)
 time.sleep(2)
 portfile=root/'state/domicile/profile/DevToolsActivePort'
 lines=portfile.read_text().splitlines();port=int(lines[0]);browser_url='ws://127.0.0.1:'+str(port)+lines[1]
 browser=CDP(browser_url);gpu_info=browser.call('SystemInfo.getInfo')['gpu'];browser.close();save('engine-gpu-info.json',gpu_info)
 print('ENGINE_GPU_RENDERER',gpu_info.get('auxAttributes',{}).get('glRenderer'),flush=True)
 before_gpu=gpu_evidence();save('gpu-before.json',before_gpu)
 renderer=gpu_info.get('auxAttributes',{}).get('glRenderer','')
 assert not re.search('llvmpipe|SwiftShader|softpipe',renderer,re.I),renderer
 assert gpu_info.get('featureStatus',{}).get('gpu_compositing')=='enabled'
 assert any(p['engine_gpu_process'] and p['render_fds'] for p in before_gpu)
 profile=root/'chrome-profile';default=profile/'Default';default.mkdir(parents=True)
 now=str(int((time.time()+11644473600)*1000000))
 bookmarks=[]
 for i in range(1,5):bookmarks.append({'date_added':now,'date_last_used':'0','guid':f'00000000-0000-4000-8000-{i:012d}','id':str(i+10),'name':f'reddit option{i} owned synthetic','type':'url','url':f'https://example.test/reddit/option{i}'})
 bookmark_roots={}
 for i,(key,name) in enumerate([('bookmark_bar','Bookmarks bar'),('other','Other bookmarks'),('synced','Mobile bookmarks')],1):bookmark_roots[key]={'children':bookmarks if key=='bookmark_bar' else [],'date_added':now,'date_last_used':'0','date_modified':now,'guid':f'00000000-0000-4000-8001-{i:012d}','id':str(i),'name':name,'type':'folder'}
 (default/'Bookmarks').write_text(json.dumps({'roots':bookmark_roots,'version':1}))
 (default/'Preferences').write_text(json.dumps({'browser':{'has_seen_welcome_page':True},'search':{'suggest_enabled':False},'credentials_enable_service':False,'profile':{'password_manager_enabled':False}}))
 chrome=os.environ.get('NATIVE_CHROME_BIN','/nix/store/45a406ndpmfa81ppqw18lrcfpnfm3lpf-google-chrome-157.0.8103.78/bin/google-chrome-stable')
 flags=['--user-data-dir='+str(profile),'--no-first-run','--no-default-browser-check','--disable-sync','--disable-background-networking','--disable-component-update','--disable-domain-reliability','--metrics-recording-only','--disable-default-apps','--password-store=basic','--use-mock-keychain','--noerrdialogs','--ozone-platform=wayland','--remote-debugging-port=0','--remote-debugging-address=127.0.0.1','--disable-search-engine-choice-screen','--disable-extensions','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--window-size=1280,720','--force-dark-mode','about:blank']
 assert Path(env['FONTCONFIG_FILE']).is_file()
 fontprobe=subprocess.run(['fc-match','sans-serif'],env=env,capture_output=True,text=True,timeout=10);save('fontconfig-probe.json',{'exit':fontprobe.returncode,'stdout':fontprobe.stdout,'stderr':fontprobe.stderr,'config':env['FONTCONFIG_FILE']});assert fontprobe.returncode==0
 flags+=os.environ.get('EXTRA_CHROME_FLAGS','').split()
 (root/'chrome-launch.txt').write_text(cli('exec',sys.executable,str(BASE/'owned_chrome_exec.py'),str(root/'owned-chrome-wayland.log'),chrome,*flags))
 deadline=time.monotonic()+25;windows=[]
 while time.monotonic()<deadline:
  windows=json.loads(cli('list-windows','--json'))
  if windows:break
  time.sleep(.2)
 if len(windows)!=1:raise RuntimeError('Expected exactly one owned native Chrome window: '+repr(windows))
 save('displays.json',json.loads(cli('list-displays','--json')));save('owned-windows.json',windows);win=str(windows[0]['id']);print('OWNED_CHROME_READY',win,flush=True)

 import http.server,urllib.parse,collections
 t0=time.monotonic();save('clocks.json',{'monotonic_origin':t0,'realtime_ns_at_origin':time.time_ns()});heartbeats=[];monitor=[];stop=threading.Event();server_state={'version':0}
 fixture='''<!doctype html><meta charset="utf-8"><title>Owned stall test</title><body style="background:#fff;font:32px monospace;margin:30px"><h1>Owned Chrome stall test</h1><div id="counter"></div><div id="bar" style="height:120px;width:200px;background:#1a68d0"></div><textarea id="editor" rows="4" cols="35"></textarea><script>
 window.ticks=0;window.rafs=0;window.keys=0;window.lastRaf=0;window.version=0;window.paintedVersion=-1;
 function frame(t){rafs++;lastRaf=t;if(!window.staticMode)requestAnimationFrame(frame)}requestAnimationFrame(frame);
 addEventListener('keydown',()=>keys++);
 setInterval(()=>{ticks++;if(window.staticMode)return;counter.textContent='Tick '+ticks+' / RAF '+rafs;bar.style.width=(100+(ticks%7)*25)+'px';bar.style.background=(ticks%2)?'#1a68d0':'#d0571a';},100);
 setInterval(()=>fetch('/heartbeat?'+new URLSearchParams({ticks,rafs,keys,tab:location.search,hidden:document.hidden,lastRaf,version,paintedVersion} )).then(r=>r.json()).then(s=>{if(window.staticMode&&version!==s.version){version=s.version;counter.textContent='Server commit '+version;bar.style.background=version%2?'#d0571a':'#1a68d0';requestAnimationFrame(()=>paintedVersion=version);}}).catch(()=>{}),500);
 </script>'''
 if os.environ.get('TEST_STATIC')=='1':fixture=fixture.replace('window.ticks=0;','window.staticMode=true;window.ticks=0;')
 class Handler(http.server.BaseHTTPRequestHandler):
  def do_GET(self):
   if self.path.startswith('/heartbeat?'):
    q=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
    heartbeats.append({'t':round(time.monotonic()-t0,6),'values':{k:v[-1] for k,v in q.items()}})
    self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(server_state).encode());return
   self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(fixture.encode())
  def log_message(self,*a):pass
 server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 fixture_url='http://localhost:'+str(server.server_port)+'/fixture'
 cp=int((profile/'DevToolsActivePort').read_text().splitlines()[0])
 def target_list(p=cp):return json.load(urllib.request.urlopen('http://127.0.0.1:'+str(p)+'/json/list',timeout=3))
 engine_target=next(t for t in target_list(port) if t.get('type')=='page' and t.get('url','').startswith('domicile://shell'))
 page=next(t for t in target_list() if t.get('type')=='page')
 chrome_cdp=CDP(page['webSocketDebuggerUrl']);chrome_cdp.s.settimeout(4)
 chrome_cdp.call('Page.navigate',{'url':fixture_url});time.sleep(2)
 initial=chrome_cdp.call('Runtime.evaluate',{'expression':'typeof ticks === \"number\" && ticks > 0','returnByValue':True})
 assert initial.get('result',{}).get('value') is True,('fixture did not load',initial)
 browser_cdp=CDP('ws://127.0.0.1:'+str(cp)+(profile/'DevToolsActivePort').read_text().splitlines()[1]);browser_cdp.s.settimeout(4)
 native_gpu=browser_cdp.call('SystemInfo.getInfo')['gpu'];save('native-gpu-info.json',native_gpu)
 native_renderer=native_gpu.get('auxAttributes',{}).get('glRenderer','')
 print('NATIVE_RENDERER',native_renderer,flush=True)
 page2=browser_cdp.call('Target.createTarget',{'url':fixture_url+'?tab=B','newWindow':os.environ.get('TEST_MULTI')=='1'})['targetId']
 time.sleep(1)
 all_windows=json.loads(cli('list-windows','--json'));save('all-test-windows.json',all_windows)
 window_ids=[str(w['id']) for w in all_windows];original_win=win
 browser_cdp.call('Target.activateTarget',{'targetId':page['id']})
 engine_cdp=CDP(engine_target['webSocketDebuggerUrl']);engine_cdp.s.settimeout(6)
 def timed(kind,fn):
  start=time.monotonic();record={'t':round(start-t0,6),'kind':kind}
  try:
   answer=fn();record.update(ok=True,seconds=round(time.monotonic()-start,6));return answer
  except Exception as e:
   record.update(ok=False,seconds=round(time.monotonic()-start,6),error=repr(e));raise
  finally:actions.append(record);save('actions.json',actions)
 def key(chord,focus=False):return timed('key '+chord,lambda:cli('key',*(['--window',win] if focus else []),chord))
 def write(text):return timed('type '+text,lambda:cli('type',text))
 def sample(label,pixels=True):
  out={'t':time.monotonic()-t0,'label':label}
  try:
   out['page']=timed('page state '+label,lambda:chrome_cdp.call('Runtime.evaluate',{'expression':'JSON.stringify({ticks,rafs,keys,version,paintedVersion,hidden:document.hidden,lastRaf,now:performance.now()})','returnByValue':True}))
  except Exception as e:out['page_error']=repr(e)
  if pixels:
   for name,c in [('engine',engine_cdp),('native',chrome_cdp)]:
    try:
     shot=timed(name+' screenshot '+label,lambda:c.call('Page.captureScreenshot',{'format':'png','fromSurface':True,'captureBeyondViewport':False}))
     (root/(label+'-'+name+'.png')).write_bytes(base64.b64decode(shot['data']))
    except Exception as e:out[name+'_error']=repr(e)
  save(label+'-state.json',out)
 def sampler():
  path=root/'owned-chrome-wayland.log';f=path.open(errors='replace');counts=collections.Counter();last_done=None;last_commit=None
  while not stop.wait(1):
   now=time.monotonic()-t0
   for line in f.readlines():
    if re.search(r'wl_surface[#@]\d+\.commit\(',line):counts['commit']+=1;last_commit=now
    if re.search(r'wl_callback[#@]\d+\.done\(',line):counts['done']+=1;last_done=now
    if re.search(r'wl_surface[#@]\d+\.frame\(',line):counts['frame_request']+=1
    if 'CompositorAnimationObserver is active for too long' in line:counts['observer_warning']+=1
   monitor.append({'t':round(now,3),'totals':dict(counts),'last_commit_t':last_commit,'last_done_t':last_done,'heartbeat':heartbeats[-1] if heartbeats else None})
   save('progress.json',monitor);save('heartbeats.json',heartbeats)
  f.close()
 threading.Thread(target=sampler,daemon=True).start()
 key('ctrl+l',True);key('Escape');cli('pointer','300,650');sample('00-baseline')
 print('BASELINE_STARTED',flush=True);time.sleep(10);sample('01-baseline-after10s')
 cycles=int(os.environ.get('TEST_CYCLES','30'));pause=float(os.environ.get('TEST_PAUSE','.1'))
 for cycle in range(cycles):
  key('ctrl+l');write('reddit');time.sleep(pause)
  if cycle==0 and os.environ.get('TEST_POPUP_SHOTS')=='1':sample('popup-initial')
  key('BackSpace');write('t option1');time.sleep(pause)
  if cycle==0 and os.environ.get('TEST_POPUP_SHOTS')=='1':sample('popup-short')
  key('ctrl+a');write('reddit');time.sleep(pause)
  if cycle==0 and os.environ.get('TEST_POPUP_SHOTS')=='1':sample('popup-expanded')
  key('Down');key('Down');key('Up');key('Escape')
  if cycle%2==0:key('ctrl+Tab')
  if os.environ.get('TEST_MULTI')=='1' and cycle%5==0:
   assert len(window_ids)==2,window_ids
   win=window_ids[(cycle//5)%2];key('Escape',True)
  if cycle%3==0:
   cli('pointer','120,20');time.sleep(pause);cli('pointer','300,650')
  if os.environ.get('TEST_OVERVIEW')=='1' and cycle%5==0:
   timed('overview show',lambda:cli('send-shell','overview','show'));time.sleep(.4);timed('overview hide',lambda:cli('send-shell','overview','hide'))
  if cycle%10==0:
   print('CYCLE',cycle,'seconds',round(time.monotonic()-t0,2),'heartbeats',len(heartbeats),flush=True);sample(f'cycle-{cycle:03}',pixels=os.environ.get('TEST_SHOTS','1')=='1')
 win=original_win;key('Escape');browser_cdp.call('Target.activateTarget',{'targetId':page['id']});key('Escape',True)
 sample('02-after-stress')
 if os.environ.get('TEST_FAULT')=='native-gpu-stop':
  # Deliberate diagnostic control, never a spontaneous reproduction.
  native_processes=browser_cdp.call('SystemInfo.getProcessInfo')['processInfo']
  save('native-processes-before-fault.json',native_processes)
  owned_gpu=[int(p['id']) for p in native_processes if p['type'].casefold()=='gpu']
  assert len(owned_gpu)==1,owned_gpu
  # CDP names this owned browser's GPU process. Verify the id is visible
  # as a GPU process in this private PID namespace before signaling it.
  gpu_argv=(Path('/proc')/str(owned_gpu[0])/'cmdline').read_bytes().split(bytes([0]))
  assert re.search(rb'(?:^|[ \x00])--type=gpu-process(?:[ \x00]|$)',bytes([0]).join(gpu_argv)),gpu_argv
  assert ('--user-data-dir='+str(profile)).encode() in bytes([0]).join(gpu_argv),gpu_argv
  fault={'type':'deliberate SIGSTOP of owned native Chrome GPU process','pid':owned_gpu[0],'begin_t':time.monotonic()-t0,'not_spontaneous_reproduction':True}
  save('fault-control.json',fault);os.kill(owned_gpu[0],signal.SIGSTOP)
  try:
   for index in range(2):
    time.sleep(3)
    state=chrome_cdp.call('Runtime.evaluate',{'expression':'JSON.stringify({ticks,rafs,hidden:document.hidden,lastRaf,now:performance.now()})','returnByValue':True})
    shot=engine_cdp.call('Page.captureScreenshot',{'format':'png','fromSurface':True,'captureBeyondViewport':False})
    (root/(f'fault-{index}-engine.png')).write_bytes(base64.b64decode(shot['data']))
    save(f'fault-{index}-state.json',{'t':time.monotonic()-t0,'page':state,'heartbeats':heartbeats[-6:],'protocol':monitor[-3:]})
  finally:
   os.kill(owned_gpu[0],signal.SIGCONT);fault['resume_t']=time.monotonic()-t0;save('fault-control.json',fault)
  time.sleep(3);sample('fault-resumed')
 print('PASSIVE_STARTED',round(time.monotonic()-t0,2),flush=True)
 for i in range(int(os.environ.get('TEST_PASSIVE','75'))):
  time.sleep(1)
  if i%20==19:print('PASSIVE',i+1,'heartbeats',len(heartbeats),'latest',monitor[-1] if monitor else None,flush=True)
 if os.environ.get('TEST_STATIC')=='1':
  # The first repaint after a long static spell is requested by the server,
  # before CDP screenshotting can incidentally wake either compositor.
  timed('server commit 1',lambda:server_state.update(version=1));time.sleep(3)
  save('post-idle-pre-capture.json',{'t':time.monotonic()-t0,'latest_reports':heartbeats[-8:],'latest_protocol':monitor[-3:]})
 sample('03-after-passive')
 stop.set();server.shutdown();save('heartbeats.json',heartbeats);save('progress.json',monitor)
 save('qualification.json',{'source':os.environ.get('TEST_SOURCE','a7bd6e7092fd1a7ad32a59d31f80a4881042e234'),'engine':'1ceb647b0beda0ed2c956786c12e3b8772438b99','driver':context['driver'],'engine_renderer':renderer,'native_renderer':native_renderer,'cycles':cycles,'elapsed':time.monotonic()-t0,'heartbeats':len(heartbeats),'actions':len(actions),'progress_samples':len(monitor),'backend':'Weston headless GL nested Wayland','test_scale':os.environ.get('TEST_SCALE','1'),'static_page':os.environ.get('TEST_STATIC')=='1','multi_window':os.environ.get('TEST_MULTI')=='1','overview':os.environ.get('TEST_OVERVIEW')=='1','deliberate_fault':os.environ.get('TEST_FAULT'),'weston_dimensions':[os.environ.get('TEST_WIDTH','1440'),os.environ.get('TEST_HEIGHT','900')],'window_count':len(json.loads(cli('list-windows','--json'))),'no_live_desktop_touched':True})
 save('gpu-after.json',gpu_evidence())
 chrome_cdp.close();browser_cdp.close();engine_cdp.close()
 print('STALL_TEST_COMPLETE',root,flush=True)

except Exception as error:
 failure=type(error).__name__+': '+str(error);save('failure.json',{'failure':failure});print('FAILURE',failure,flush=True)
finally:
 # Only exact private-profile Chrome processes in this private PID namespace.
 owned=[]
 for proc in Path('/proc').iterdir():
  if not proc.name.isdigit():continue
  try:
   args=(proc/'cmdline').read_bytes().decode(errors='replace').split('\0')
   if any('--user-data-dir='+str(root/'chrome-profile') in a for a in args):owned.append(int(proc.name))
  except (FileNotFoundError,PermissionError,ProcessLookupError):pass
 for pid in owned:
  try:os.kill(pid,signal.SIGTERM)
  except ProcessLookupError:pass
 time.sleep(.3)
 for p in reversed(children):
  if p.poll() is None:
   try:os.killpg(p.pid,signal.SIGTERM)
   except ProcessLookupError:pass
   try:p.wait(timeout=8)
   except subprocess.TimeoutExpired:
    print('OWNED_PROCESS_GROUP_REQUIRED_SIGKILL',p.pid,flush=True);os.killpg(p.pid,signal.SIGKILL);p.wait()
 for f in logs:f.close()
 print('ARTIFACTS',root,flush=True)
 for name in ['weston.log','domicile.log']:
  p=root/name
  if failure and p.exists():print(name,p.read_text()[-8000:],flush=True)
if failure:raise SystemExit(1)
