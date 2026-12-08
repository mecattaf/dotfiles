import json, os, pathlib, subprocess, tempfile

assert pathlib.Path('/proc/1/comm').read_text().strip() == 'bwrap'
assert not pathlib.Path(f'/run/user/{os.getuid()}/systemd/private').exists()
root = pathlib.Path(tempfile.mkdtemp(prefix='artifact-uri-', dir='/tmp'))
chrome = '/nix/store/45a406ndpmfa81ppqw18lrcfpnfm3lpf-google-chrome-157.0.8103.78/bin/google-chrome-stable'
env = {k:v for k,v in os.environ.items() if k not in ('DISPLAY','WAYLAND_DISPLAY','DBUS_SESSION_BUS_ADDRESS','SSH_AUTH_SOCK')}
env['HOME'] = str(root/'home'); pathlib.Path(env['HOME']).mkdir()
results = {'root':str(root), 'chrome':chrome, 'version':subprocess.check_output([chrome,'--version'],env=env,text=True).strip(), 'cases':{}}
for name in ('plain','hash#snapshot','query?snapshot'):
    snapshot = root/name; snapshot.mkdir()
    page = snapshot/'index.html'
    page.write_text('<!doctype html><title>Fixture</title><p>ARTIFACT_PROBE_OK</p>')
    variants = {'current_raw':'file://'+str(page), 'native_encoded':page.as_uri()}
    results['cases'][name] = {}
    for kind, url in variants.items():
        profile = root/('profile-'+name.replace('#','h').replace('?','q')+'-'+kind)
        args = [chrome,'--headless','--no-sandbox','--disable-gpu','--disable-background-networking','--disable-component-update','--no-first-run','--no-default-browser-check','--user-data-dir='+str(profile),'--dump-dom',url]
        run = subprocess.run(args,env=env,capture_output=True,text=True,timeout=25)
        (root/(profile.name+'.stderr')).write_text(run.stderr)
        (root/(profile.name+'.html')).write_text(run.stdout)
        loaded = '<p>ARTIFACT_PROBE_OK</p>' in run.stdout
        results['cases'][name][kind] = {'url':url,'exit':run.returncode,'correct_document_loaded':loaded,'stderr_log':str(root/(profile.name+'.stderr'))}
assert all(v['native_encoded']['correct_document_loaded'] for v in results['cases'].values()), results
assert results['cases']['plain']['current_raw']['correct_document_loaded']
assert not results['cases']['hash#snapshot']['current_raw']['correct_document_loaded']
assert not results['cases']['query?snapshot']['current_raw']['correct_document_loaded']
results['passed'] = True
(root/'result.json').write_text(json.dumps(results,indent=2)+'\n')
print(json.dumps(results,indent=2))
