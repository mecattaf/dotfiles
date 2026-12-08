import os,pathlib,subprocess,tempfile,time,threading,json,io,statistics
from PIL import Image

assert pathlib.Path('/proc/1/comm').read_text().strip()=='bwrap'
base=pathlib.Path(tempfile.mkdtemp(prefix='clipvault-resources-',dir='/tmp'));os.umask(0o077)
ld='/nix/store/r3hvhzl5fxhrgn0rfy5g7rda17702pj4-glibc-2.44-57/lib/ld-linux-x86-64.so.2'
libs='/nix/store/r3hvhzl5fxhrgn0rfy5g7rda17702pj4-glibc-2.44-57/lib:/nix/store/0iv8glcslgfcgn371lbjr5jjw5a6cqir-gcc-15.3.0-lib/lib'
cv=[ld,'--library-path',libs,'/tmp/clipboard-selection-20261203/clipvault']
expected_exe=ld
if os.environ.get('CLIPVAULT_PROOF_BINARY'):
    cv=[os.environ['CLIPVAULT_PROOF_BINARY']]
    expected_exe=os.path.realpath(cv[0])
env=dict(os.environ)
for name in ['HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME']:
    p=base/name.lower();p.mkdir();env[name]=str(p)
db=base/'history.db'
def png(size):
    img=Image.frombytes('RGB',size,os.urandom(size[0]*size[1]*3));out=io.BytesIO();img.save(out,format='PNG');img.close();return out.getvalue()
inputs={'small_text':b'UTF-8 caf\xc3\xa9 clipboard text, not real data\n','png_1080p':png((1920,1080)),'png_4k':png((3840,2160))}
report={'root':str(base),'sampling':'VmHWM from proc after executable became ld-linux (actual exec reset); 250us sampler; may miss brief final peak; no inherited Python ru_maxrss','cases':{}}
for name,data in inputs.items():
    samples=[]
    for i in range(10 if name=='small_text' else 3):
        # Use a fresh DB each time so previous image copies do not distort initialization.
        db=base/(name+'-'+str(i)+'.db')
        t=time.monotonic();p=subprocess.Popen(cv+['--database',str(db),'store','--max-entry-length','33554432','--max-entry-age','0s'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
        hwm=[];finished=threading.Event()
        def watch():
            while not finished.is_set():
                try:
                    if os.path.realpath('/proc/'+str(p.pid)+'/exe')==expected_exe:
                        for line in pathlib.Path('/proc/'+str(p.pid)+'/status').read_text().splitlines():
                            if line.startswith('VmHWM:'):hwm.append(int(line.split()[1]))
                except (FileNotFoundError,ProcessLookupError):pass
                time.sleep(.00025)
        thread=threading.Thread(target=watch);thread.start();out,err=p.communicate(data,timeout=20);elapsed=(time.monotonic()-t)*1000;finished.set();thread.join()
        if p.returncode:raise RuntimeError(err.decode())
        samples.append({'ms':elapsed,'observed_vm_hwm_kib':max(hwm) if hwm else None})
    report['cases'][name]={'bytes':len(data),'samples':samples,'median_ms':statistics.median(v['ms'] for v in samples)}
report['limits']='Short-lived store process only; no resident clipboard watcher/Domicile memory, idle CPU, battery, GUI or physical-client measurements.'
report['binary']=cv
pathlib.Path(os.environ.get('CLIPVAULT_PROOF_OUTPUT','/tmp/clipboard-selection-20261203/clipvault-resource-results.json')).write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
