#!/usr/bin/env bash
# Acceptance test for `vm`, run on the NAS against the live Strix. It starts
# real VMs and needs no root here. Usage: live.sh [VM_COMMAND...]
set -uo pipefail
vm=("${@:-vm}")
host=strix-coordinator
port=19222
fails=0
check() { # NAME COMMAND...
  local name=$1
  shift
  if "$@"; then echo "ok   $name"; else
    echo "FAIL $name"
    fails=$((fails + 1))
  fi
}
units() { ssh "$host" 'systemctl list-units --no-legend --plain "vm-*.service"' | cut -d' ' -f1; }
clean() { [ -z "$(ssh "$host" 'ls -d /tmp/vm-*/ 2>/dev/null; pgrep -x -f "microvm@vm .*"')$(units)" ]; }
until_true() { # SECONDS COMMAND...
  local end=$((SECONDS + $1))
  shift
  until "$@"; do
    [ "$SECONDS" -lt "$end" ] || return 1
    sleep 1
  done
}

[ -z "$(units)" ] || {
  echo "another VM is running on $host; try later" >&2
  exit 2
}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work" || exit 1
git init -q .
echo 'ignored' >.gitignore
echo tracked >tracked
git add . && rm tracked # listed by git, gone from disk
echo secret >ignored
echo new >'un tracked'

"${vm[@]}" -- sh -c 'node -v; chromium --version; mkdir -p out; echo ok > out/x' >log 2>&1
check "command exits 0" [ $? = 0 ]
check "node and chromium answer" grep -qzP 'v\d+\..*\n.*Chromium \d+' log
check "out/ came back" grep -qx ok out/x
"${vm[@]}" -- sh -c '[ "$1" = "a b" ] && [ -e "un tracked" ] && [ ! -e ignored ] && [ ! -e tracked ]' _ 'a b'
check "arguments survive, ignored files stay home" [ $? = 0 ]
"${vm[@]}" -- false
check "false exits 1" [ $? = 1 ]
check "nothing is left on $host" clean

"${vm[@]}" browser "$port" >browser.log 2>&1 &
pid=$!
check "browser prints its address" until_true 90 grep -q "127.0.0.1:$port" browser.log
check "DevTools names Chrome" grep -q '"Browser": "Chrome/' <(curl -s "http://127.0.0.1:$port/json/version")
check "no chrome process here" [ "$(pgrep -c chrom)" = 0 ]
kill "$pid"
wait "$pid"
check "stopping the browser leaves nothing" clean

"${vm[@]}" -- sleep 300 >killed.log 2>&1 &
pid=$!
until_true 60 eval '[ -n "$(units)" ]'
ssh "$host" "sudo systemctl kill $(units)"
wait "$pid"
check "a killed VM exits 125" [ $? = 125 ]
check "a killed VM leaves nothing" clean
exit "$((fails > 0))"
