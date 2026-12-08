#!/usr/bin/env python3
"""Private native swap qualification: no forced :preserve, no source save."""
import json, os, subprocess, tempfile, time
from pathlib import Path

assert Path('/proc/1/comm').read_text().strip()=='bwrap', 'use runtime-test'
BIN='/nix/store/b5ns7hrwg25il4h4k695snjqnl63v381-neovim-unwrapped-0.13.0-nightly+8cf5599/bin/nvim'
OPTIONS='/tmp/dotfiles-efficiency-audit-20261203/native-source/home/dot_config/nvim/lua/options.lua'
root=Path(tempfile.mkdtemp(prefix='nvim-autoswap-',dir='/tmp'))
env={'HOME':str(root/'home'),'PATH':'/run/current-system/sw/bin:/etc/profiles/per-user/tom/bin','LANG':'C.UTF-8','TERM':'xterm-kitty','XDG_CONFIG_HOME':str(root/'config'),'XDG_DATA_HOME':str(root/'data'),'XDG_STATE_HOME':str(root/'state'),'XDG_CACHE_HOME':str(root/'cache'),'XDG_RUNTIME_DIR':str(root/'run'),'NVIM_APPNAME':'nvim-remote'}
for name in ['home','config','data','state','cache','run']:(root/name).mkdir()
filename=root/'named.txt';filename.write_text('DISK ORIGINAL\n')
init=root/'init.lua';init.write_text('dofile('+json.dumps(OPTIONS)+')\n')
sock=root/'server.sock'
out=open(root/'server-output.log','wb')
p=subprocess.Popen([BIN,'--headless','-u',str(init),'--listen',str(sock),str(filename)],env=env,cwd=root,stdin=subprocess.DEVNULL,stdout=out,stderr=out)
def rpc(code):
    expr="json_encode(luaeval('(function() "+code.replace("'","''")+" end)()'))"
    r=subprocess.run([BIN,'--server',str(sock),'--remote-expr',expr],env=env,cwd=root,text=True,capture_output=True,timeout=5)
    assert r.returncode==0,(r.returncode,r.stdout,r.stderr)
    return json.loads(r.stdout)
def inject(keys):
    return rpc('return vim.api.nvim_input(vim.json.decode([=['+json.dumps(keys)+']=]))')
def buffers():
    return rpc("return vim.tbl_map(function(b) return {id=b,name=vim.api.nvim_buf_get_name(b),lines=vim.api.nvim_buf_get_lines(b,0,-1,true),modified=vim.bo[b].modified,swap=vim.fn.swapname(b)} end,vim.tbl_filter(function(b) return vim.api.nvim_buf_is_loaded(b) and vim.bo[b].buftype=='' end,vim.api.nvim_list_bufs()))")
def wait_buffer(name,lines):
    until=time.monotonic()+3
    while time.monotonic()<until:
        for b in buffers():
            if b['name']==name and b['lines']==lines and b['modified']:return b
        time.sleep(.025)
    raise AssertionError(('buffer did not converge',buffers()))
try:
    until=time.monotonic()+3
    while time.monotonic()<until and not sock.exists():
        assert p.poll() is None,'private server exited'
        time.sleep(.02)
    assert sock.exists()
    inject('iNAMED-DRAFT\nSECOND-LINE\x1b')
    named=wait_buffer(str(filename),['NAMED-DRAFT','SECOND-LINEDISK ORIGINAL'])
    inject(':enew\riUNNAMED-DRAFT\nSECOND-DRAFT-LINE\x1b')
    unnamed=wait_buffer('',['UNNAMED-DRAFT','SECOND-DRAFT-LINE'])
    # More than the declared100ms inactivity interval; no :preserve and no :write.
    time.sleep(.65)
    before=buffers()
    settings=rpc('return {swapfile=vim.bo.swapfile,updatecount=vim.o.updatecount,updatetime=vim.o.updatetime,directory=vim.o.directory}')
    swap_stats=[]
    for b in [named,unnamed]:
        path=Path(b['swap']);assert path.is_file() and path.stat().st_size>0
        swap_stats.append({'buffer':b['id'],'path':str(path),'bytes':path.stat().st_size})
    assert filename.read_text()=='DISK ORIGINAL\n'
    p.kill();p.wait(timeout=3)
    recovered=[]
    for label,b,target in [('named',named,str(filename)),('unnamed',unnamed,unnamed['swap'])]:
        output=root/(label+'-recovered.json')
        code='lua vim.fn.writefile({vim.json.encode(vim.api.nvim_buf_get_lines(0,0,-1,true))},'+json.dumps(str(output))+')'
        r=subprocess.run([BIN,'--headless','-u',str(init),'-r',target,'-c',code,'-c','qall!'],env=env,cwd=root,text=True,capture_output=True,timeout=8)
        (root/(label+'-recovery.log')).write_text(r.stdout+'\n'+r.stderr)
        lines=json.loads(output.read_text()) if output.exists() else None
        recovered.append({'label':label,'exit':r.returncode,'lines':lines,'expected':b['lines'],'passed':r.returncode==0 and lines==b['lines']})
    result={'root':str(root),'binary':BIN,'before':before,'settings':settings,'swap_stats':swap_stats,'recovery':recovered,'source_file_unchanged':filename.read_text()=='DISK ORIGINAL\n','forced_preserve':False,'isolated':True,'mode':'headless real input API, native options, no desktop transport'}
    (root/'results.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2),flush=True)
    assert all(x['passed'] for x in recovered), 'native automatic swap recovery incomplete; see result/logs'
finally:
    if p.poll() is None:p.kill();p.wait(timeout=3)
    out.close()
