import json,os,signal,subprocess,sys,tempfile,time,re,hashlib,urllib.request,base64,threading
from cdp_rpc import CDP
from pathlib import Path
BASE=Path('/tmp/domicile-chrome-omnibox-isolated-20261202')
LABEL=os.environ.get('BENCH_LABEL','omnibox-edit-dark1')
assert re.fullmatch(r'[A-Za-z0-9._-]{1,30}',LABEL)
WESTON='/nix/store/w71g5spcsr3llv8byjjsp7b5yjs0dg9j-weston-16.0.0/bin/weston'
VULKAN='/nix/store/awmp4y0sjsb2n226cp6n862w9qasyr7z-vulkan-tools-1.4.363.0/bin/vulkaninfo'
DOMICILE='/nix/store/7k90c0gjk2hwbafpl8hn5bjkma2pb87g-domicile-0.0.0/bin/domicile'
CONFIG=str(BASE/'assets/domicile.tsx')
KITTY='/nix/store/5z9slbjj2rmzn6k43zr3nhz9bfbv59wp-kitty-0.50.0/bin/kitty'
os.umask(0o077)
if '--inner' not in sys.argv:
 root=Path(tempfile.mkdtemp(prefix=LABEL+'-gl60-',dir=BASE))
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
 for i in range(30):(apps/f'owned-fixture-{i:02}.desktop').write_text(f'[Desktop Entry]\nType=Application\nName=Owned synthetic app {i:02}\nExec=/run/current-system/sw/bin/true\nIcon=/tmp/domicile-matched-gpu-20261202/assets/icon.png\nTerminal=false\n')
 print('PRIVATE_RUN',root,flush=True)
 with (root/'private-dbus.log').open('w') as buslog:result=subprocess.run(['/nix/store/zxa3zcxg8r9850mii1ahxwdxj9f99401-dbus-1.16.2/bin/dbus-run-session','--config-file='+str(BASE/'assets/session-bus.conf'),'--',sys.executable,__file__,'--inner',str(root)],env=env,stderr=buslog)
 print('PRIVATE_DBUS_LOG',root/'private-dbus.log',flush=True)
 raise SystemExit(result.returncode)
root=Path(sys.argv[-1]);env=os.environ.copy();children=[];logs=[];actions=[]
assert not Path('/dev/kfd').exists()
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
 weston=spawn([WESTON,'--backend=headless','--renderer=gl','--shell=kiosk','--no-config','--idle-time=0','--socket=wayland-amd','--width=1440','--height=900','--scale=1','--refresh-rate=60000','--fake-seat','--log='+str(root/'weston.log')],'weston-stdio.txt')
 socket=Path(env['XDG_RUNTIME_DIR'])/'wayland-amd'
 deadline=time.monotonic()+15
 while not socket.exists():
  if weston.poll() is not None:raise RuntimeError('Weston exited before its socket was ready')
  if time.monotonic()>deadline:raise RuntimeError('Weston socket timeout')
  time.sleep(.1)
 print('WESTON_READY',flush=True)
 env.update(WAYLAND_DISPLAY='wayland-amd',OZONE='wayland',DOMICILE_ENGINE_ARGS='--remote-debugging-port=0 --remote-debugging-address=127.0.0.1')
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
 assert 'Intel' in renderer and not re.search('llvmpipe|SwiftShader|softpipe',renderer,re.I),renderer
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
 chrome='/nix/store/45a406ndpmfa81ppqw18lrcfpnfm3lpf-google-chrome-157.0.8103.78/bin/google-chrome-stable'
 flags=['--user-data-dir='+str(profile),'--no-first-run','--no-default-browser-check','--disable-sync','--disable-background-networking','--disable-component-update','--disable-domain-reliability','--metrics-recording-only','--disable-default-apps','--password-store=basic','--use-mock-keychain','--disable-crash-reporter','--noerrdialogs','--ozone-platform=wayland','--remote-debugging-port=0','--remote-debugging-address=127.0.0.1','--disable-search-engine-choice-screen','--disable-extensions','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost','--window-size=1280,720','--force-dark-mode','about:blank']
 assert Path(env['FONTCONFIG_FILE']).is_file()
 fontprobe=subprocess.run(['fc-match','sans-serif'],env=env,capture_output=True,text=True,timeout=10);save('fontconfig-probe.json',{'exit':fontprobe.returncode,'stdout':fontprobe.stdout,'stderr':fontprobe.stderr,'config':env['FONTCONFIG_FILE']});assert fontprobe.returncode==0
 (root/'chrome-launch.txt').write_text(cli('exec',sys.executable,str(BASE/'owned_chrome_exec.py'),str(root/'owned-chrome-wayland.log'),chrome,*flags))
 deadline=time.monotonic()+25;windows=[]
 while time.monotonic()<deadline:
  windows=json.loads(cli('list-windows','--json'))
  if windows:break
  time.sleep(.2)
 if len(windows)!=1:raise RuntimeError('Expected exactly one owned native Chrome window: '+repr(windows))
 save('owned-windows.json',windows);win=str(windows[0]['id']);print('OWNED_CHROME_READY',win,flush=True)
 targets=json.load(urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/json/list',timeout=5));page=next(x for x in targets if x.get('type')=='page' and x.get('url','').startswith('domicile://shell'));page_cdp=CDP(page['webSocketDebuggerUrl'])
 def popup_dom(label):
  try:
   cp=int((profile/'DevToolsActivePort').read_text().splitlines()[0]);targets=json.load(urllib.request.urlopen('http://127.0.0.1:'+str(cp)+'/json/list',timeout=5));popup=next(t for t in targets if t.get('type')=='browser_ui' and 'omnibox-popup' in t.get('url',''));p=CDP(popup['webSocketDebuggerUrl']);p.s.settimeout(1)
   expression="""JSON.stringify((()=>{const out=[];function walk(root){for(const e of root.children||[]){if(!['SCRIPT','STYLE','LINK','SVG','PATH'].includes(e.tagName)){const attrs={};for(const k of ['role','aria-selected','selected','hidden','aria-hidden','data-index'])if(e.hasAttribute(k))attrs[k]=e.getAttribute(k);const props={};for(const k of ['selectedMatchIndex','selectedIndex','matchIndex','selected','line','selection'])try{const v=e[k];if(['string','number','boolean'].includes(typeof v))props[k]=v}catch{};if(Object.keys(attrs).length||Object.keys(props).length||/match|result|row|popup|dropdown/i.test(e.tagName))out.push({tag:e.tagName,id:e.id,attrs,props,text:(e.innerText||e.textContent||'').slice(0,200)});if(e.shadowRoot)walk(e.shadowRoot);walk(e)}}}walk(document);return {visibility:document.visibilityState,focus:document.hasFocus(),width:innerWidth,height:innerHeight,dpr:devicePixelRatio,elements:out}})())"""
   value=p.call('Runtime.evaluate',{'expression':expression,'returnByValue':True});p.close();save(label+'-popup-dom.json',value)
  except Exception as error:save(label+'-popup-dom-error.json',{'error':type(error).__name__+': '+str(error)})
 def shot(label,delay=.15):
  time.sleep(delay)
  data=page_cdp.call('Page.captureScreenshot',{'format':'png','fromSurface':True,'captureBeyondViewport':False});(root/(label+'.png')).write_bytes(base64.b64decode(data['data']))
  save(label+'-windows.json',json.loads(cli('list-windows','--json')))
  popup_dom(label)
 def action(chord,focus=False):
  start=time.monotonic_ns();answer=cli('key',*(['--window',win] if focus else []),chord);actions.append({'chord':chord,'focus_once':focus,'start_ns':start,'end_ns':time.monotonic_ns(),'success':True});save('actions.json',actions)
 def pointer(xy,label):
  start=time.monotonic_ns();cli('pointer',xy);actions.append({'kind':'pointer-move-no-buttons','xy':xy,'label':label,'start_ns':start,'end_ns':time.monotonic_ns()});save('actions.json',actions)
 def query(label):
  action('ctrl+l',focus=True);cli('type','reddit');time.sleep(.6);shot(label)
 time.sleep(2);shot('00-baseline')
 pointer('300,650','outside-before-first-query');query('01-outside-query')
 action('BackSpace');shot('01a-after-backspace',delay=0)
 cli('type','t option1');shot('01b-after-write-else-immediate',delay=0);shot('01c-after-write-else-settled',delay=.25)
 action('ctrl+a');cli('type','reddit');shot('01d-full-replacement-immediate',delay=0);shot('01e-full-replacement-settled',delay=.25)
 pointer('300,210','move-over-no-click');shot('02-over-before-arrows',delay=0);shot('03-over-settled')
 for i,chord in enumerate(['Down','Down','Up']):action(chord);shot(f'04-over-arrow-{i}-{chord.lower()}',delay=0)
 pointer('300,650','move-outside-no-click');shot('05-outside-returned',delay=0)
 for i,chord in enumerate(['Down','Up']):action(chord);shot(f'06-outside-arrow-{i}-{chord.lower()}',delay=0)
 action('Escape');pointer('300,210','reverse-over-before-query');query('07-reverse-over-query')
 pointer('300,650','reverse-move-outside');shot('08-reverse-outside',delay=0)
 for i,chord in enumerate(['Down','Down','Up']):action(chord);shot(f'09-reverse-outside-arrow-{i}-{chord.lower()}',delay=0)
 pointer('300,210','reverse-move-over');shot('10-reverse-over',delay=0)
 for i,chord in enumerate(['Down','Up']):action(chord);shot(f'11-reverse-over-arrow-{i}-{chord.lower()}',delay=0)
 action('Escape');pointer('300,650','escape-reopen-outside');query('12-escape-reopen-no-navigation')
 action('Down');action('Down');shot('13-before-only-enter');action('Return');time.sleep(.7)
 cp=int((profile/'DevToolsActivePort').read_text().splitlines()[0]);targets=json.load(urllib.request.urlopen('http://127.0.0.1:'+str(cp)+'/json/list',timeout=5));save('final-enter-targets.json',[{'type':t.get('type'),'url':t.get('url')} for t in targets])
 query('14-after-enter-reopen-outside')
 for i,chord in enumerate(['Down','Down','Up']):action(chord);shot(f'15-after-enter-arrow-{i}-{chord.lower()}',delay=0)
 page_cdp.close()
 save('gpu-after.json',gpu_evidence());save('qualification.json',{'backend':'Weston16 headless GL nested Wayland','chrome_version':'157.0.8103.78','profile':'new synthetic bookmark-only private profile; no personal history','window_count':len(windows),'native_actions':len(actions),'screenshots':sorted(p.name for p in root.glob('*.png')),'no_live_session_touched':True,'no_physical_display_or_capture':True,'network':'backgroundnetwork disabled; all hostnames except localhost resolved NOTFOUND','settings':{'reduced_motion':True,'window_effects':False},'pointer_trials':{'outside-popup':'300,650','over-popup-row':'300,210'},'design':'within-query crossover bothdirections, Escape-reopen and finalEnter-reopen; browserUI DOM sampled AFTER screenshots; ownChrome WAYLAND_DEBUG only','limits':['Synthetic bookmark suggestions; history not yet seeded','One scale1 nested viewport; no physical scanout claim','Pointer-row placement must be verified against captured popup geometry']})
 print('SYNTHETIC_OMNIBOX_SEQUENCE_COMPLETE',root,flush=True)
except Exception as error:
 failure=type(error).__name__+': '+str(error);save('failure.json',{'failure':failure});print('FAILURE',failure,flush=True)
finally:
 # Only exact private-profile Chrome processes in this private PID namespace.
 owned=[]
 for proc in Path('/proc').iterdir():
  if not proc.name.isdigit():continue
  try:
   args=(proc/'cmdline').read_bytes().decode(errors='replace').split('\0')
   if '--user-data-dir='+str(root/'chrome-profile') in args:owned.append(int(proc.name))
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
