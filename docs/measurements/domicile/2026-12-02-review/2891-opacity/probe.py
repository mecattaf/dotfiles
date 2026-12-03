import json,os,subprocess,tempfile,time,pathlib,sys
harness=pathlib.Path(__file__).resolve().parent
bins=pathlib.Path(os.environ.get('DOMICILE_PROBE_BIN_DIR','target/debug')).resolve()
mode=sys.argv[1]
if mode not in ('geometry','geometry-inverse'):raise SystemExit('usage: probe.py geometry|geometry-inverse')
phase=os.environ.get('PROBE_PHASE','unknown')
with tempfile.TemporaryDirectory(prefix='opacity-2891-') as name:
 d=pathlib.Path(name);(d/'home').mkdir();(d/'config.json').write_text('{"output":{"displays":[{"name":"left","size":[1920,1080]}]}}')
 env=os.environ.copy();env.update(HOME=str(d/'home'),XDG_RUNTIME_DIR=str(d),XDG_CACHE_HOME=str(d/'cache'),DBUS_SYSTEM_BUS_ADDRESS='unix:path='+str(d/'no-system-bus'),DOMICILE_OPACITY_TRACE=str(d/'trace'),LD_LIBRARY_PATH=str(harness)+':'+env.get('LD_LIBRARY_PATH',''),RUST_LOG='info,domicile_compositor=debug')
 out=open(d/'comp.log','w+')
 comp=subprocess.Popen([str(bins/'domicile-compositor'),'--chrome-socket',str(d/'chrome.sock'),'--session',str(d/'session.json'),'--config',str(d/'config.json'),'--engine-socket',str(d/'fake.sock'),'--software-compositing','yes'],env=env,stdout=out,stderr=out)
 client=None
 try:
  until=time.monotonic()+15
  while not (d/'session.json').exists():
   if comp.poll() is not None:raise RuntimeError('compositor exited '+str(comp.returncode))
   if time.monotonic()>until:raise RuntimeError('session not published')
   time.sleep(.02)
  session=json.loads((d/'session.json').read_text());print('session keys',list(session))
  env.update(WAYLAND_DISPLAY=session['wayland_display'],DOMICILE_OPACITY_PROBE=mode)
  cout=open(d/'client.log','w+')
  client=subprocess.Popen([str(bins/'test-client'),'--trace','--translucent'],env=env,stdout=cout,stderr=cout)
  until=time.monotonic()+10
  while time.monotonic()<until:
   cout.flush()
   trace_now=(d/'trace').read_text() if (d/'trace').exists() else ''
   enough_submits=sum(l.startswith('SUBMIT') for l in trace_now.splitlines()) >= 2
   if 'OPACITY PROBE committed' in (d/'client.log').read_text() and enough_submits:
    break
   if client.poll() is not None:raise RuntimeError('client exited '+str(client.returncode))
   time.sleep(.02)
  else:raise RuntimeError('no no-buffer remap submit observed')
  trace=(d/'trace').read_text();print(trace)
  (harness/(mode+'-'+phase+'-trace.txt')).write_text(trace)
  (harness/(mode+'-'+phase+'-client.log')).write_text((d/'client.log').read_text())
  (harness/(mode+'-'+phase+'-comp.log')).write_text((d/'comp.log').read_text())
  submits=[l for l in trace.splitlines() if l.startswith('SUBMIT')]
  if mode.startswith('geometry'):
   assert len(submits)>=2, submits
   expected='opaque=1' if mode=='geometry-inverse' else 'opaque=0'
   assert expected in submits[-1], 'remapped opacity must match new crop: '+submits[-1]
  else:
   assert 'SET_OPAQUE surface=1 crop=0,0,0,0 opaque=0' in trace,'clear_opaque_region commit must update engine'
 finally:
  if client is not None:
   client.terminate();client.wait(timeout=5)
  comp.terminate();comp.wait(timeout=5)
  print('compositor log tail:\n'+(d/'comp.log').read_text()[-2500:])
