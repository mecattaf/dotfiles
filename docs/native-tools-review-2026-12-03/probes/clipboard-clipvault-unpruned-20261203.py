import os,pathlib,tempfile,subprocess,sqlite3,json,time
assert pathlib.Path('/proc/1/comm').read_text().strip()=='bwrap'
base=pathlib.Path(tempfile.mkdtemp(prefix='clipvault-unpruned-',dir='/tmp'));os.umask(0o077)
binary='/nix/store/zngnbc1lzzbanbd0khyxqyk9x4mi5hy2-clipvault-linked-sqlite-proof-1.3.0/bin/clipvault'
env=dict(os.environ)
for name in ['HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME']:
    p=base/name.lower();p.mkdir();env[name]=str(p)
db=base/'origin.db';replica=base/'nas-replica.db'
cmd=[binary,'--database',str(db),'store','--max-entries','0','--max-entry-age','0s','--max-entry-length','33554432']
t=time.monotonic()
subprocess.run(cmd,input=b'SYNTHETIC_OLD_ENTRY',env=env,capture_output=True,check=True)
c=sqlite3.connect(db);c.execute('UPDATE clipboard SET last_updated=1');c.commit();c.close()
for i in range(1005):subprocess.run(cmd,input=('SYNTHETIC_COPY_'+str(i)).encode(),env=env,capture_output=True,check=True)
c=sqlite3.connect(db);count=c.execute('SELECT count(*) FROM clipboard').fetchone()[0];old=c.execute('SELECT count(*) FROM clipboard WHERE last_updated=1').fetchone()[0];c.close()
if count!=1006 or old!=1:raise RuntimeError(('Zero-mode retention failed',count,old))
sync='/nix/store/ffhy6snfvmn0j5bcp068l0m5pcjnyjvh-sqlite-rsync-3.53.3/bin/sqlite3_rsync'
subprocess.run([sync,str(db),str(replica)],env=env,capture_output=True,check=True)
c=sqlite3.connect(replica);destination=c.execute('SELECT count(*) FROM clipboard').fetchone()[0];integrity=c.execute('PRAGMA integrity_check').fetchone()[0];c.close()
if destination!=1006 or integrity!='ok':raise RuntimeError(('Replica lost rows',destination,integrity))
result={'passed':True,'root':str(base),'store_options':cmd[3:],'count_origin':count,'ancient_row_retained':old==1,'count_replica':destination,'integrity':integrity,'elapsed_ms':(time.monotonic()-t)*1000,'note':'Synthetic unique payloads only; repeated identical copies are deduplicated by nativeClipvault, not separate event records. No Wayland/NAS/WAN test.'}
pathlib.Path('/tmp/clipboard-selection-20261203/clipvault-unpruned-results.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
