import json,os,signal,subprocess,sys,tempfile,time,re,hashlib,urllib.request,base64,threading
from cdp_rpc import CDP
from pathlib import Path
BASE=Path('/tmp/domicile-matched-gpu-20261202')
LABEL=os.environ.get('BENCH_LABEL','matched')
assert re.fullmatch(r'[A-Za-z0-9._-]{1,30}',LABEL)
WESTON='/nix/store/w71g5spcsr3llv8byjjsp7b5yjs0dg9j-weston-16.0.0/bin/weston'
VULKAN='/nix/store/awmp4y0sjsb2n226cp6n862w9qasyr7z-vulkan-tools-1.4.363.0/bin/vulkaninfo'
DOMICILE='/nix/store/w5in5zxn5s4jxrqn099b5llwlrk50w2m-domicile-0.0.0/bin/domicile'
CONFIG=str(BASE/'assets/domicile.tsx')
KITTY='/nix/store/5z9slbjj2rmzn6k43zr3nhz9bfbv59wp-kitty-0.50.0/bin/kitty'
os.umask(0o077)
if '--inner' not in sys.argv:
 root=Path(tempfile.mkdtemp(prefix=LABEL+'-gl60-',dir=BASE))
 env=os.environ.copy()
 for key in list(env):
  if key.startswith('DOMICILE_') or key in ['DISPLAY','WAYLAND_DISPLAY','SWAYSOCK','I3SOCK','XDG_VTNR','XDG_SESSION_ID','XDG_SESSION_TYPE','XDG_CURRENT_DESKTOP','XDG_SESSION_DESKTOP','DBUS_SESSION_BUS_ADDRESS','SSH_AUTH_SOCK','LIBGL_ALWAYS_SOFTWARE','MESA_LOADER_DRIVER_OVERRIDE','VK_DRIVER_FILES','VK_ICD_FILENAMES','PIPEWIRE_REMOTE','PIPEWIRE_RUNTIME_DIR','PULSE_SERVER']:env.pop(key,None)
 for name in ['home','cache','config','state','data']:(root/name).mkdir()
 env.update(HOME=str(root/'home'),XDG_CACHE_HOME=str(root/'cache'),XDG_CONFIG_HOME=str(root/'config'),XDG_STATE_HOME=str(root/'state'),XDG_DATA_HOME=str(root/'data'),XDG_DATA_DIRS=str(root/'data')+':/nix/store/w5in5zxn5s4jxrqn099b5llwlrk50w2m-domicile-0.0.0/share:/run/opengl-driver/share',DBUS_SYSTEM_BUS_ADDRESS='unix:path='+str(root/'no-system-bus'))
 env.update(XDG_CONFIG_DIRS=str(BASE/'assets/empty-config'),FONTCONFIG_FILE=str(BASE/'assets/fontconfig.conf'),FONTCONFIG_PATH=str(BASE/'assets/empty-config'),LANG='C.UTF-8',LC_ALL='C.UTF-8',TZ='UTC',PULSE_SERVER='unix:'+env['XDG_RUNTIME_DIR']+'/no-pulse',PIPEWIRE_RUNTIME_DIR=env['XDG_RUNTIME_DIR']+'/no-pipewire',PIPEWIRE_REMOTE='no-pipewire')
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
 save('gpu-before.json',gpu_evidence())
 windows=[]
 for workspace in ['1','2']:
  cli('send-shell','workspace',workspace)
  state=root/('fixture-state-'+workspace)
  receipt=cli('exec',KITTY,'--class','domicile-owned-matched-'+workspace,'--title','Owned synthetic fixture '+workspace,'-o','cursor_blink_interval=0','-o','background_opacity=1.0','-o','linux_display_server=wayland','-o','font_family=DejaVu Sans Mono','-o','font_size=12','-e',sys.executable,str(BASE/'fixture.py'),str(state))
  (root/('fixture-launch-'+workspace+'.txt')).write_text(receipt)
  deadline=time.monotonic()+15
  while not(state/'state.json').exists():
   if time.monotonic()>deadline:raise RuntimeError('Owned Kitty fixture did not become ready')
   time.sleep(.1)
 cli('send-shell','workspace','1')
 windows=json.loads(cli('list-windows','--json'));assert len(windows)==2 and all(w.get('app','').startswith('domicile-owned-matched-') for w in windows)
 save('owned-windows.json',windows);save('displays.json',json.loads(cli('list-displays','--json')))
 save('workspaces.json',json.loads(cli('send-shell','get-workspaces')))
 actual_configs=list(Path(env['XDG_RUNTIME_DIR']).glob('domicile-*/config.json'));assert len(actual_configs)==1
 cfg=json.loads(actual_configs[0].read_text());assert cfg['theme']['reduced_motion'] is False
 assert cfg['shell_options']['effects']['windows'] is True and cfg['shell_options']['wallpaper']['rotate'] is False
 save('full-motion-settings.json',{'theme':cfg['theme'],'shell_options':cfg['shell_options']})
 print('TWO_OWNED_FIXTURES_FULL_MOTION_VERIFIED',flush=True)
 sequence=[('overview','show'),('overview','hide'),('launcher',),('launcher',),('workspace','2'),('workspace','1')]
 warmup=[]
 for words in sequence:
  begin=time.monotonic_ns();cli('send-shell',*words);warmup.append({'command':['send-shell',*words],'start_ns':begin,'end_ns':time.monotonic_ns()});time.sleep(1)
 save('warmup-actions.json',warmup);time.sleep(2)
 tracefile=root/'matched-ui.pftrace'
 recorder=subprocess.Popen([DOMICILE,'trace','--seconds','20',str(tracefile)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1,start_new_session=True);children.append(recorder)
 trace_log=(root/'trace-recording.log').open('w');logs.append(trace_log);recording=False
 for line in recorder.stdout:
  trace_log.write(line);trace_log.flush()
  if 'Recording for 20 s' in line:recording=True;break
 if not recording:raise RuntimeError('Native trace never entered recording state')
 print('NATIVE_TRACE_RECORDING',flush=True);time.sleep(.5)
 actor_start=time.monotonic_ns();actor_boot=time.clock_gettime_ns(time.CLOCK_BOOTTIME);actor_wall=time.time_ns()
 for cycle in range(2):
  for words in sequence:
   start=time.monotonic_ns();answer=cli('send-shell',*words);end=time.monotonic_ns()
   actions.append({'cycle':cycle,'action':' '.join(words),'command':['send-shell',*words],'start_ns':start,'end_ns':end,'success':True})
   save('actions.json',actions);time.sleep(1)
 print('TWO_CYCLES_FINISHED',flush=True)
 save('actor-actions.json',{'label':LABEL,'phase':'finished','client_monotonic_ns_start':actor_start,'client_boottime_ns_start':actor_boot,'client_realtime_ns_start':actor_wall,'duration_seconds':(time.monotonic_ns()-actor_start)/1e9,'actions':actions,'failure':None,'owned_nested':True,'owned_fixture_only':True,'no_live_user_session_touched':True})
 for line in recorder.stdout:trace_log.write(line);trace_log.flush()
 if recorder.wait(timeout=10)!=0:raise RuntimeError('Native trace recorder failed')
 print('NATIVE_TRACE_SAVED',tracefile.stat().st_size,flush=True)
 save('gpu-after.json',gpu_evidence())
 targets=json.load(urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/json/list',timeout=5))
 page=next(x for x in targets if x.get('type')=='page' and x.get('url','').startswith('domicile://shell'))
 page_cdp=CDP(page['webSocketDebuggerUrl']);shot=page_cdp.call('Page.captureScreenshot',{'format':'png','fromSurface':True,'captureBeyondViewport':False});page_cdp.close()
 (root/'owned-preview-cdp.png').write_bytes(base64.b64decode(shot['data']))
 print('CDP_OWNED_PREVIEW_SAVED',flush=True)
 after=gpu_evidence();save('gpu-after.json',after)
 gl=(root/'weston.log').read_text();dl=(root/'domicile.log').read_text()
 save('qualification.json',{'vulkan_probe_exit':probe.returncode,'weston_renderer_lines':[s for s in gl.splitlines() if re.search('GL renderer|GL vendor|OpenGL|renderD|refresh|mode ',s,re.I)],'domicile_renderer_lines':[s for s in dl.splitlines() if re.search('EGL vendor|GL renderer|OpenGL renderer|render node|dmabuf|software rasterizer',s,re.I)],'software_fallback_in_weston':bool(re.search('llvmpipe|softpipe|SwiftShader',gl,re.I)),'software_fallback_in_domicile':bool(re.search('llvmpipe|softpipe|SwiftShader|software rasterizer',dl,re.I)),'actual_engine_gpu_render_fd':any(p['engine_gpu_process'] and p['render_fds'] for p in after),'backend':'matched nested Wayland on Weston16 headless GL','output':'1440x900 scale1 refresh60000mHz','actions':len(actions),'limits':['No physical input or display scanout','No cross-machine performance claim before matched backend/run']})
 print('QUALIFICATION',root/'qualification.json',flush=True)
except Exception as error:
 failure=type(error).__name__+': '+str(error);save('failure.json',{'failure':failure});print('FAILURE',failure,flush=True)
finally:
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
