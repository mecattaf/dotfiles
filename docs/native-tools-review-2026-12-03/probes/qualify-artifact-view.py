import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

assert Path('/proc/1/comm').read_text().strip() == 'bwrap'
assert not Path(f'/run/user/{os.getuid()}/systemd/private').exists()
wrapper = sys.argv[1]
chrome = '/nix/store/45a406ndpmfa81ppqw18lrcfpnfm3lpf-google-chrome-157.0.8103.78/bin/google-chrome-stable'
root = Path(tempfile.mkdtemp(prefix='artifact-view-wrapper-', dir='/tmp'))
env = {k: v for k, v in os.environ.items() if k not in (
    'DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'SSH_AUTH_SOCK')}
env['HOME'] = str(root / 'home')
Path(env['HOME']).mkdir()
wrapper_env = {**env, 'ARTIFACT_VIEW_DRY_RUN': '1', 'WAYLAND_DISPLAY': 'fixture-only'}
prefix = 'google-chrome-stable --app='
results = {'root': str(root), 'wrapper': wrapper, 'chrome': chrome,
           'chrome_version': subprocess.check_output([chrome, '--version'], env=env, text=True).strip(),
           'cases': []}
for i, name in enumerate(('plain', 'space name', 'hash#snapshot', 'query?snapshot',
                          'percent%snapshot', 'café 雪')):
    snapshot = root / name
    snapshot.mkdir()
    page = snapshot / 'index.html'
    marker = f'ARTIFACT_WRAPPER_OK_{i}'
    page.write_text(f'<!doctype html><title>Fixture</title><p>{marker}</p>')
    output = subprocess.check_output([wrapper, str(snapshot)], env=wrapper_env, text=True).rstrip('\n')
    assert output.startswith(prefix), output
    url = output[len(prefix):]
    assert url == page.resolve().as_uri(), (name, url)
    profile = root / f'profile-{i}'
    command = [chrome, '--headless', '--no-sandbox', '--disable-gpu',
               '--disable-background-networking', '--disable-component-update',
               '--no-first-run', '--no-default-browser-check',
               f'--user-data-dir={profile}', '--dump-dom', url]
    run = subprocess.run(command, env=env, capture_output=True, text=True, timeout=25)
    (root / f'chrome-{i}.stderr').write_text(run.stderr)
    (root / f'chrome-{i}.html').write_text(run.stdout)
    loaded = f'<p>{marker}</p>' in run.stdout
    assert run.returncode == 0 and loaded, (name, run.returncode, run.stderr)
    results['cases'].append({'name': name, 'url': url, 'correct_document_loaded': loaded})
url = 'https://example.invalid/path?query=one#anchor'
assert subprocess.check_output([wrapper, url], env=wrapper_env, text=True).rstrip('\n') == prefix + url
missing = root / 'missing-index'
missing.mkdir()
invalid = subprocess.run([wrapper, str(missing)], env=wrapper_env, capture_output=True, text=True)
assert invalid.returncode != 0 and 'has no index.html' in invalid.stderr
results['explicit_url_preserved'] = True
results['missing_index_rejected'] = True
results['passed'] = True
(root / 'result.json').write_text(json.dumps(results, indent=2) + '\n')
print(json.dumps(results, indent=2))
