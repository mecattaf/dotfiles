#!/bin/sh
# sqlite3_rsync owns the wire protocol. Its dedicated native SSH command keeps
# history transfer out of the terminal's interactive machine connection.
exec @ssh@ -T -o BatchMode=yes -o StrictHostKeyChecking=yes \
  -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
  -o ControlMaster=no -o ControlPath=none "$@"
