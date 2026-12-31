#!/usr/bin/env bash
# strix-purge against a throwaway scratch root: it skips while scratch is in
# use and empties it otherwise. systemctl is a stub, so nothing real restarts.
#
#   ~/.local/bin/runtime-test -- bash tests/strix-scratch/purge-test.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
purge=$here/../../hosts/strix-coordinator/strix-purge.sh

work=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$work"' EXIT
root=$work/scratch
mkdir -p "$work/bin"
cat > "$work/bin/systemctl" <<STUB
#!/usr/bin/env bash
if [ "\$1" = list-units ]; then cat "$work/units"; else echo "\$*" >> "$work/calls"; fi
STUB
chmod +x "$work/bin/systemctl"

seed() {
  rm -rf "$root"
  : > "$work/units"
  : > "$work/calls"
  mkdir -p "$root"/{tmp/job,var-tmp,microvms/vm1,coredump,home/tom/.cache/deep} \
    "$root/tmp/systemd-private-x-foo.service-y/tmp"
  chmod 1777 "$root/tmp" "$root/var-tmp"
  chmod 0700 "$root/home/tom"
  touch "$root/tmp/job/a" "$root/tmp/.hidden" "$root/var-tmp/b" "$root/coredump/core" \
    "$root/microvms/vm1/disk.img" "$root/home/tom/.cache/deep/c"
}
# Run with a window of $1 minutes; the script text is what the unit runs.
run() {
  PATH="$work/bin:$PATH" STRIX_PURGE_ROOT=$root STRIX_PURGE_MINUTES=$1 \
    bash -euo pipefail "$purge" > "$work/out" 2>&1
}
fail() {
  echo "FAIL: $1"
  cat "$work/out"
  exit 1
}
kept() { # NAME PATTERN
  grep -q "busy.*$2" "$work/out" || fail "$1: no reason printed"
  [ -e "$root/tmp/job/a" ] && [ -e "$root/home/tom/.cache/deep/c" ] || fail "$1: files are gone"
  [ ! -s "$work/calls" ] || fail "$1: a unit was restarted"
  echo "ok: skips, $1"
}

seed
run 60
kept "a file changed in the last hour" "changed in the last 60 minutes"

# Three-second window from here on: everything seeded is old after the sleep.
seed
(cd "$root/tmp/job" && exec sleep 300) &
sitter=$!
sleep 5
run 0.05
kept "a process sits in the fake /tmp" "pid $sitter works in"
kill "$sitter"
wait "$sitter" 2>/dev/null || true

(cd "$root/home/tom/.cache" && exec sleep 300) &
sitter=$!
sleep 0.2
run 0.05
kept "a process sits below a home" "pid $sitter works in"
kill "$sitter"
wait "$sitter" 2>/dev/null || true

echo "vm-build.service loaded active running x" > "$work/units"
run 0.05
kept "a microVM unit is active" "vm-build.service"
: > "$work/units"

# An idle login shell sits in the home itself and does not count.
(cd "$root/home/tom" && exec sleep 300) &
sitter=$!
sleep 0.2
run 0.05
left=$(cd "$root" && find . -mindepth 1 | LC_ALL=C sort | tr '\n' ' ')
want="./coredump ./home ./home/tom ./microvms ./tmp ./tmp/systemd-private-x-foo.service-y ./tmp/systemd-private-x-foo.service-y/tmp ./var-tmp "
[ "$left" = "$want" ] || fail "idle: left $left"
[ "$(stat -c %a "$root/tmp" "$root/var-tmp" "$root/home/tom" | tr '\n' ' ')" = "1777 1777 700 " ] ||
  fail "idle: a mode changed"
[ "$(cat "$work/calls")" = "restart home-manager-tom.service
restart nix-gc.service" ] || fail "idle: wrong units: $(cat "$work/calls")"
echo "ok: empties scratch when idle, keeps the directories and running services' private /tmp"

rmdir "$root/microvms"
if run 0.05; then fail "a missing directory passed"; fi
echo "ok: fails on an unexpected layout"
