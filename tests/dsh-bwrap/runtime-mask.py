"""Run under runtime-test with the built dsh-bwrap executable as argv[1]."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

runtime = Path('/run/user') / str(os.getuid())
if (Path('/proc/1/comm').read_text().strip() != 'bwrap' or
        (runtime / 'bus').exists() or (runtime / 'systemd/private').exists()):
    sys.exit('a private runtime-test namespace is required')

with tempfile.TemporaryDirectory(dir='/var/tmp') as ws, \
        socket.socket(socket.AF_UNIX) as old, socket.socket(socket.AF_UNIX) as core:
    worker = runtime / 'agency-floor/floor.worker.sock'
    server = runtime / 'agency-core/default.sock'
    for sock, path in [(old, worker), (core, server)]:
        path.parent.mkdir()
        sock.bind(str(path))
    env = dict(os.environ, AGENCY_FLOOR_SOCKET=str(worker), AGENCY_CORE_SOCKET=str(server),
               AGENCY_FLOOR_LAUNCH_FILE=f'{ws}/token')
    visible = subprocess.check_output([
        sys.argv[1], '--ro-bind', '/', '/', '--dev', '/dev', '--unshare-pid',
        '--proc', '/proc', '--die-with-parent', '--tmpfs', '/tmp', '--bind', ws, ws,
        '--', 'ls', '-A', str(runtime),
    ], env=env)
    if visible:
        sys.exit('user runtime exposed in dsh sandbox')
