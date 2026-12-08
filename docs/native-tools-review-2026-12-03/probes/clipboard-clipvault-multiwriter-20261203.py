import os,pathlib,subprocess,tempfile,time,concurrent.futures,sqlite3,json
assert pathlib.Path('/proc/1/comm').read_text().strip()=='bwrap'
base=pathlib.Path(tempfile.mkdtemp(prefix='clipvault-writers-',dir='/tmp'));os.umask(0o077)
binary='/nix/store/zngnbc1lzzbanbd0khyxqyk9x4mi5hy2-clipvault-linked-sqlite-proof-1.3.0/bin/clipvault'
env=dict(os.environ)
for name in ['HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME']:
    p=base/name.lower();p.mkdir();env[name]=str(p)
report={'root':str(base),'binary':binary,'cases':{}}
for label,serialize in [('direct',False),('flock_serialized',True)]:
    db=base/(label+'.db');lock=base/(label+'.lock')
    cmd=[binary,'--database',str(db),'store','--max-entry-age','0s','--max-entries','3']
    if serialize:cmd=['/run/current-system/sw/bin/flock',str(lock)]+cmd
    subprocess.run(cmd,input=b'warmup',env=env,capture_output=True,check=True)
    def store(i):
        t=time.monotonic();p=subprocess.run(cmd,input=('synthetic-'+str(i)).encode(),env=env,capture_output=True,timeout=15)
        return {'returncode':p.returncode,'ms':(time.monotonic()-t)*1000,'error':p.stderr.decode()}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(store,range(240)))
    c=sqlite3.connect(db);count=c.execute('SELECT count(*) FROM clipboard').fetchone()[0];integrity=c.execute('PRAGMA integrity_check').fetchone()[0];c.close()
    report['cases'][label]={'count':count,'integrity':integrity,'results':results,'failures':sum(v['returncode']!=0 for v in results)}
pathlib.Path('/tmp/clipboard-selection-20261203/clipvault-multiwriter-results.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
