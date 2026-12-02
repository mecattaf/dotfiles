import os,sys
from pathlib import Path
log=Path(sys.argv[1]);assert log.is_relative_to(Path('/tmp/domicile-chrome-omnibox-isolated-20261202'))
fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600);os.dup2(fd,2);os.close(fd)
os.environ['WAYLAND_DEBUG']='client'
os.execv(sys.argv[2],sys.argv[2:])
