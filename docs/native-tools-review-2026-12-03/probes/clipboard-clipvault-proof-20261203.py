import os, pathlib, subprocess, tempfile, time, sqlite3, hashlib, json, statistics, threading, io

base=pathlib.Path(tempfile.mkdtemp(prefix='clipvault-proof-',dir='/tmp'))
assert pathlib.Path('/proc/1/comm').read_text().strip()=='bwrap'
assert not pathlib.Path(f'/run/user/{os.getuid()}/systemd/private').exists()
os.umask(0o077)
ld='/nix/store/r3hvhzl5fxhrgn0rfy5g7rda17702pj4-glibc-2.44-57/lib/ld-linux-x86-64.so.2'
libs='/nix/store/r3hvhzl5fxhrgn0rfy5g7rda17702pj4-glibc-2.44-57/lib:/nix/store/0iv8glcslgfcgn371lbjr5jjw5a6cqir-gcc-15.3.0-lib/lib'
cv=[ld,'--library-path',libs,'/tmp/clipboard-selection-20261203/clipvault']
if os.environ.get('CLIPVAULT_PROOF_BINARY'):
    cv=[os.environ['CLIPVAULT_PROOF_BINARY']]
rsync='/nix/store/ffhy6snfvmn0j5bcp068l0m5pcjnyjvh-sqlite-rsync-3.53.3/bin/sqlite3_rsync'
env=dict(os.environ)
for name in ['HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME']:
    p=base/name.lower();p.mkdir();env[name]=str(p)
for name in ['WAYLAND_DISPLAY','DISPLAY','SSH_AUTH_SOCK']:
    env.pop(name,None)
db=base/'origin.db';replica=base/'replica.db'
def run(args,data=None,check=True):
    start=time.monotonic()
    p=subprocess.run(args,input=data,env=env,capture_output=True,timeout=20)
    elapsed=(time.monotonic()-start)*1000
    if check and p.returncode:raise RuntimeError((args,p.returncode,p.stderr.decode()))
    return p,elapsed
def store(data,db_path=db,limit=1000,maxbytes=33554432,check=True):
    return run(cv+['--database',str(db_path),'store','--max-entry-length',str(maxbytes),'--max-entry-age','0s','--max-entries',str(limit)],data,check)
def rows(path):
    c=sqlite3.connect(path)
    tables=c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    candidates=[]
    for (name,) in tables:
        columns=[v[1] for v in c.execute('PRAGMA table_info('+name+')')]
        if 'content' in columns:candidates.append((name,columns))
    if len(candidates)!=1:raise RuntimeError(candidates)
    table,_=candidates[0]
    result=c.execute('SELECT id,content FROM '+table+' ORDER BY id').fetchall();c.close()
    return result
def active_table(connection):
    for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if 'content' in [v[1] for v in connection.execute('PRAGMA table_info('+name+')')]:
            return name
    raise RuntimeError('No clipboard payload table')
def digest(path):
    return [(v,hashlib.sha256(bytes(b)).hexdigest()) for v,b in rows(path)]
report={'root':str(base),'version':run(cv+['--version'])[0].stdout.decode().strip(),'sqlite_runtime':sqlite3.sqlite_version,'isolated':True,'tests':{}}
text=b' leading spaces\nUTF-8 caf\xc3\xa9\ntrailing spaces  \n'
from PIL import Image
image=Image.frombytes('RGB',(1920,1080),os.urandom(1920*1080*3));stream=io.BytesIO();image.save(stream,format='PNG');png=stream.getvalue();image.close()
binary=os.urandom(33554432)
for name,data in [('text',text),('png_above_5mb',png),('binary_32mib',binary)]:
    p,ms=store(data)
    matching=[ident for ident,raw in rows(db) if bytes(raw)==data]
    if len(matching)!=1:raise RuntimeError((name,'missing exact content'))
    got,_=run(cv+['--database',str(db),'get',str(matching[0])])
    if got.stdout!=data:raise RuntimeError((name,'roundtrip mismatch'))
    report['tests'][name]={'bytes':len(data),'store_ms':ms,'sha256':hashlib.sha256(data).hexdigest(),'exact_cli_roundtrip':True}
c=sqlite3.connect(db);report['journal_mode']=c.execute('PRAGMA journal_mode').fetchone()[0];c.close()
report['database_mode']=oct(db.stat().st_mode&0o777)
report['sqlite_last_writer_version_number']=int.from_bytes(db.read_bytes()[96:100],'big')
before=len(rows(db));store(b'X'*33554433);report['tests']['oversize_rejected']={'count_before':before,'count_after':len(rows(db)),'returns_success':True}
if len(rows(db))!=before:raise RuntimeError('oversize accepted unexpectedly')
reader=sqlite3.connect(db);reader.execute('BEGIN');reader.execute('SELECT count(*) FROM '+active_table(reader)).fetchone()
held=[]
for i in range(5):
    _,ms=store(('held-reader-'+str(i)).encode());held.append(ms)
reader.rollback();reader.close();report['tests']['active_read_transaction_stores_ms']=held
writer_results=[];writer_errors=[]
def writer():
    try:
        for i in range(35):
            p,ms=store(('concurrent-'+str(i)).encode(),check=False)
            writer_results.append({'returncode':p.returncode,'ms':ms,'error':p.stderr.decode()})
            time.sleep(.015)
    except Exception as error:writer_errors.append(repr(error))
t=threading.Thread(target=writer);t.start()
p,ms=run([rsync,str(db),str(replica),'-v']);t.join()
integrity=sqlite3.connect(replica).execute('PRAGMA integrity_check').fetchone()[0]
if integrity!='ok' or writer_errors or any(v['returncode'] for v in writer_results):raise RuntimeError(('concurrency failure',integrity,writer_errors,writer_results))
report['tests']['concurrent_native_replication']={'replication_ms':ms,'stdout':p.stdout.decode(),'writer_results':writer_results,'integrity':integrity,'replica_entries':len(rows(replica))}
p,ms=run([rsync,str(db),str(replica),'-v'])
if digest(db)!=digest(replica):raise RuntimeError('final replica logical mismatch')
report['tests']['quiescent_catchup']={'ms':ms,'stdout':p.stdout.decode(),'logical_bytes_identical':True,'entries':len(rows(db))}
# Eviction can trigger upstream VACUUM; exercise it while another reader remains.
evict=base/'eviction.db';store(binary[:8*1024*1024],evict,limit=2)
reader=sqlite3.connect(evict);reader.execute('BEGIN');reader.execute('SELECT count(*) FROM '+active_table(reader)).fetchone()
p,ms=store(binary[8*1024*1024:16*1024*1024],evict,limit=1,check=False)
reader.rollback();reader.close()
report['tests']['large_eviction_under_reader']={'returncode':p.returncode,'ms':ms,'error':p.stderr.decode(),'entries':len(rows(evict))}
if p.returncode:raise RuntimeError(('eviction failed',report['tests']['large_eviction_under_reader']))
report['tests']['default_database_path']=str(pathlib.Path(env['XDG_DATA_HOME'])/'clipvault.db')
report['limits']='Synthetic private local database replication only; no real clipboard or Wayland capture, physical client, SSH WAN, power failure, idle watcher resources or NAS archive UI qualification.'
report['binary']=cv
report['passed']=True
pathlib.Path(os.environ.get('CLIPVAULT_PROOF_OUTPUT','/tmp/clipboard-selection-20261203/clipvault-proof-results.json')).write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
