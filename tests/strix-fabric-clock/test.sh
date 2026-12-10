# checks.strix-fabric-clock: drive the coordinator's exact strix-fabric-clock
# against a fake amdgpu sysfs tree. A background loop plays the kernel: it
# turns the level written to pp_dpm_fclk back into the level table, printed
# the way Linux 7.3.4 prints it (smu_v14_0_0_emit_clk_levels), with '*' on
# the forced level ("follow") or stuck on level 3 ("lag").
# Usage: bash test.sh <path to strix-fabric-clock>
set -euo pipefail
clock=$1
root=$PWD/sys
dev=$root/bus/pci/drivers/amdgpu/0000:c2:00.0
mkdir -p "$dev"

table() {
  local i=0 f
  for f in 400 800 1000 1200 1400 1600 1800 2000; do
    if [ "$i" = "$1" ]; then printf '%d: %uMhz *\n' "$i" "$f"; else printf '%d: %uMhz \n' "$i" "$f"; fi
    i=$((i + 1))
  done
}

kernel() {
  while [ -e "$dev/.run" ]; do
    c=$(cat "$dev/pp_dpm_fclk")
    case $c in
      [0-9])
        if [ "$1" = follow ]; then table "$c"; else table 3; fi > "$dev/.new"
        mv "$dev/.new" "$dev/pp_dpm_fclk"
        ;;
    esac
    sleep 0.05
  done
}

start_kernel() {
  echo auto > "$dev/power_dpm_force_performance_level"
  table 5 > "$dev/pp_dpm_fclk"
  touch "$dev/.run"
  kernel "$1" &
  kpid=$!
}

stop_kernel() {
  rm -f "$dev/.run"
  wait "$kpid"
}

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# status reads, changes nothing
start_kernel follow
out=$("$clock" status "$root")
grep -q ': auto$' <<< "$out" || fail "status did not print the mode"
grep -q '^5: 1600Mhz \*$' <<< "$out" || fail "status did not print the table"
[ "$(cat "$dev/power_dpm_force_performance_level")" = auto ] || fail "status changed the mode"

# hold: manual, top level (7) marked
"$clock" hold "$root" || fail "hold failed with a following kernel"
[ "$(cat "$dev/power_dpm_force_performance_level")" = manual ] || fail "hold did not set manual"
grep -q '^7: 2000Mhz \*$' "$dev/pp_dpm_fclk" || fail "hold did not force level 7"

# release: auto
"$clock" release "$root" || fail "release failed"
[ "$(cat "$dev/power_dpm_force_performance_level")" = auto ] || fail "release did not set auto"
stop_kernel

# hold that never takes: exit 1 after the wait, the GPU back in auto
start_kernel lag
rc=0
"$clock" hold "$root" || rc=$?
stop_kernel
[ "$rc" = 1 ] || fail "a hold that never took exited $rc, not 1"
[ "$(cat "$dev/power_dpm_force_performance_level")" = auto ] || fail "a failed hold left the GPU in $(cat "$dev/power_dpm_force_performance_level")"

# no amdgpu device: exit 1
rc=0
"$clock" status "$PWD/empty" || rc=$?
[ "$rc" = 1 ] || fail "no device exited $rc, not 1"

echo "strix-fabric-clock: status, hold, release, failed hold, no device: ok"
