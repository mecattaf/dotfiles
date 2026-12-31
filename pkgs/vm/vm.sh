# Run a command, or a headless browser, in a throwaway VM on the Strix.
# See docs/microvm.md. Packaged by modules/agent-offload.nix.
host=strix-coordinator
guest=${VM_GUEST:-/etc/vm/guest}

usage() {
  echo "usage: vm -- COMMAND [ARG...]   run in a copy of this directory; ./out comes back" >&2
  echo "       vm browser [PORT]        headless Chromium, DevTools on 127.0.0.1:PORT (9222)" >&2
  exit 2
}

remote() { ssh -o BatchMode=yes "$host" "$@"; }

case "${1:-}" in
  --)
    shift
    [ $# -gt 0 ] || usage
    mode=run
    here=$(pwd -P)
    case "$HOME/" in
      "${here%/}/"*)
        echo "vm: refusing to copy $here, which holds your home" >&2
        exit 2
        ;;
    esac
    ;;
  browser)
    [ $# -le 2 ] || usage
    mode=browser
    port=${2:-9222}
    [[ $port =~ ^[0-9]+$ ]] || usage
    set -- chromium --headless --remote-debugging-port=9222 \
      --user-data-dir=/tmp/chromium about:blank
    ;;
  *) usage ;;
esac

if ! dir=$(remote "test -x $guest/bin/microvm-run && mktemp -d /tmp/vm-XXXXXXXX"); then
  echo "vm: $host is unreachable or has no $guest" >&2
  exit 125
fi
[[ $dir =~ ^/tmp/vm-[A-Za-z0-9]+$ ]] || {
  echo "vm: unexpected directory from $host: $dir" >&2
  exit 125
}
id=${dir#/tmp/}

# shellcheck disable=SC2329 # the EXIT trap calls it
cleanup() {
  trap '' INT TERM HUP
  remote "sudo systemctl stop $id.service 2>/dev/null; rm -rf -- $dir" ||
    echo "vm: could not remove $dir on $host" >&2
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

if [ "$mode" = run ]; then
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git ls-files -coz --exclude-standard |
      rsync -a --from0 --files-from=- --ignore-missing-args ./ "$host:$dir/work/"
  else
    rsync -a ./ "$host:$dir/work/"
  fi
fi
printf '%q ' "$@" | remote "mkdir -p $dir/work/.vm && cd $dir/work/.vm && rm -f exit && cat >cmd && : >log"

start="sudo systemd-run --quiet --unit $id --uid tom --wait --pipe --collect \
  -p RuntimeMaxSec=4h -p WorkingDirectory=$dir $guest/bin/microvm-run"

if [ "$mode" = browser ]; then
  ssh -o BatchMode=yes -o ExitOnForwardFailure=yes \
    -L "127.0.0.1:$port:$dir/devtools.sock" "$host" "$start >$dir/console 2>&1" </dev/null &
  tunnel=$!
  until curl -sf -m 2 "http://127.0.0.1:$port/json/version" >/dev/null 2>&1; do
    kill -0 "$tunnel" 2>/dev/null || {
      echo "vm: the browser VM did not start" >&2
      exit 125
    }
    sleep 0.5
  done
  echo "http://127.0.0.1:$port"
  wait "$tunnel" || true
  exit 0
fi

# The log is a plain file on the Strix, so it can be followed while the job runs.
remote "$start >$dir/console 2>&1 </dev/null & tail -n +1 -f --pid=\$! $dir/work/.vm/log; wait" </dev/null &
wait $! || true

rsync -a --ignore-missing-args --safe-links "$host:$dir/work/out" ./
if ! status=$(remote "cat $dir/work/.vm/exit 2>/dev/null"); then
  echo "vm: the VM ended before the command did; its console:" >&2
  remote "tail -n 40 $dir/console" >&2 || true
  exit 125
fi
exit "$status"
