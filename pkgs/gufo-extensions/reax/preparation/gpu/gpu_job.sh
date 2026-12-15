#!/usr/bin/env bash
# One GPU job = one lock acquisition. Usage (inside `runtime-test --allow-gpu <node> --`):
#   bash --noprofile --norc run/gpu_job.sh <step-id> <payload.sh> <max_seconds> <need_avail_gib>
# Exit 75: preflight failed or lock busy (nothing ran). Exit 76: contention abort. Else payload rc.
# Never wait or retry on a busy lock. Never touches llama-swap except GET /running.
set -uo pipefail
STEP=${1:?step id}; PAYLOAD=${2:?payload}; MAX=${3:-3000}; NEED=${4:-50}
Q=/tmp/reax-gpu-qualification
# Absolute tool paths, fixed at kit-install time (overridable for tests).
CURL=${CURL:-/run/current-system/sw/bin/curl}
JQ=${JQ:-/etc/profiles/per-user/tom/bin/jq}
FLOCK=${FLOCK:-/run/current-system/sw/bin/flock}
PYTHON3=${PYTHON3:-/etc/profiles/per-user/tom/bin/python3}
LOCK=$Q/gpu.lock   # the kit's own lock (the earlier shared lock directory was removed on 2026-12-10)
GTT=/sys/class/drm/card1/device/mem_info_gtt_used
VRAM=/sys/class/drm/card1/device/mem_info_vram_used
case "$STEP" in *[!A-Za-z0-9._-]*|"") echo "bad step id" >&2; exit 2;; esac
STARTED=$(date -u +%Y-%m-%dT%H:%M:%SZ)
OUT=$Q/out/$STEP-$(date -u +%Y%m%dT%H%M%SZ); mkdir -p "$OUT" || exit 75
exec >>"$OUT/job.log" 2>&1
export PYTHON3 CURL JQ
avail(){ awk '/^MemAvailable:/{print int($2/1048576)}' /proc/meminfo; }
swapn(){ "$CURL" -fsS --max-time 5 http://127.0.0.1:8731/running | "$JQ" '.running|length'; }
status(){ # rc contention peak_gtt min_avail note
  "$PYTHON3" -I - "$@" <<'PY'
import json,sys
step,out,started,rc,cont,peak,minav,note=sys.argv[1:9]
json.dump({"step":step,"rc":int(rc),"started":started,"ended":__import__("time").strftime("%Y-%m-%dT%H:%M:%SZ",__import__("time").gmtime()),
 "peak_gtt":int(peak or 0),"min_avail_kib":int(minav or 0),"contention":cont=="1","note":note},open(out+"/status.json","w"),indent=1)
PY
}
# Lane priority: development steps are named after their package (e1-, l2-, c5-, a4-, r4-, v1-, wp-...);
# every other step is a lane step. A lane step that cannot start leaves flags/lane-wants; development
# steps refuse while that flag is younger than 20 minutes, so the lane gets the next free window.
# A lane step that acquires the lock removes the flag. LANE=0/1 in the env overrides the name.
WANT=$Q/flags/lane-wants
case "$STEP" in [eElLcCvV][0-9]-*|[aArR][0-9]-*|wp-*) LANE=${LANE:-0};; *) LANE=${LANE:-1};; esac
# Critical-path priority (fast-track): e5-* and fc-* steps outrank both lane and development steps.
PRIOW=$Q/flags/prio-wants
case "$STEP" in e5-*|fc-*|r4-*|v1-*|c5-*) PRIO=1;; *) PRIO=0;; esac
want_lane(){ if [ "$PRIO" = 1 ]; then mkdir -p "$Q/flags"; echo "$STEP $(date -u +%FT%TZ)" > "$PRIOW"
  elif [ "$LANE" = 1 ]; then mkdir -p "$Q/flags"; echo "$STEP $(date -u +%FT%TZ)" > "$WANT"; fi; return 0; }
refuse(){ echo "PREFLIGHT REFUSED: $*"; want_lane; status "$STEP" "$OUT" "$STARTED" 75 0 0 0 "preflight: $*"; exit 75; }
echo "job $STEP start $STARTED payload=$PAYLOAD max=$MAX need=${NEED}GiB"

# 1. PREFLIGHT (no lock held)
for t in "$CURL" "$JQ" "$FLOCK" "$PYTHON3"; do [ -x "$t" ] || refuse "missing tool $t"; done
[ "$(hostname)" = strix-coordinator ] || refuse "hostname $(hostname)"
[ -c /dev/kfd ] || refuse "/dev/kfd is not a char device"
[ -c /dev/dri/renderD128 ] || refuse "/dev/dri/renderD128 is not a char device"
[ -f "$PAYLOAD" ] || refuse "payload $PAYLOAD missing"
if [ "$PRIO" != 1 ] && [ -e "$PRIOW" ] && [ $(( $(date +%s) - $(stat -c %Y "$PRIOW") )) -lt 1200 ]; then
  refuse "critical-path priority: a job is waiting ($(cat "$PRIOW" 2>/dev/null))"
fi
if [ "$PRIO" != 1 ] && [ "$LANE" != 1 ] && [ -e "$WANT" ] && [ $(( $(date +%s) - $(stat -c %Y "$WANT") )) -lt 1200 ]; then
  refuse "lane priority: a lane job is waiting ($(cat "$WANT" 2>/dev/null))"
fi
n=$(swapn) || refuse "cannot query llama-swap /running"
[ "$n" = 0 ] || refuse "llama-swap has $n model(s) loaded"
a=$(avail); [ "$a" -ge "$NEED" ] || refuse "MemAvailable ${a} GiB < need $NEED GiB"
g=$(cat "$GTT" 2>/dev/null) || refuse "cannot read GTT counter"
[ "$g" -lt $((2*1024*1024*1024)) ] || refuse "GTT used $g >= 2 GiB"
[ -e "$LOCK" ] || : > "$LOCK" || refuse "cannot create lock file"

# 2. LOCK inside isolation; busy means stop
exec 9<>"$LOCK"
if ! "$FLOCK" --exclusive --nonblock 9; then
  echo "LOCK BUSY"; lslocks 2>&1 | head -20; want_lane
  status "$STEP" "$OUT" "$STARTED" 75 0 0 0 "lock busy"; exit 75
fi
n=$(swapn) || n=err
if [ "$n" != 0 ]; then echo "llama-swap loaded after lock ($n)"; exec 9>&-; status "$STEP" "$OUT" "$STARTED" 75 0 0 0 "swap loaded after lock"; exit 75; fi
[ "$PRIO" = 1 ] && rm -f "$PRIOW"
[ "$LANE" = 1 ] && [ "$PRIO" != 1 ] && rm -f "$WANT"

# 3. SAMPLER (1 Hz, fd 9 closed)
( while :; do echo "$(date +%s.%3N) $(cat $GTT) $(cat $VRAM) $(awk '/^MemAvailable:/{print $2}' /proc/meminfo)"; sleep 1; done ) >"$OUT/mem.tsv" 9>&- &
SAMPLER=$!
# 4. PAYLOAD (inherits fd 9)
timeout --signal=TERM --kill-after=60 "$MAX" bash --noprofile --norc "$PAYLOAD" "$OUT" &
PID=$!
# 5. WATCHDOG (fd 9 closed)
(
  while kill -0 $PID 2>/dev/null; do
    sleep 5
    s=$(swapn 2>/dev/null) || s=0
    a=$(avail)
    if [ "$s" != 0 ] || [ "$a" -lt 8 ]; then
      echo "contention swap=$s avail=${a}GiB" > "$OUT/contention"
      kill -TERM $PID 2>/dev/null; break
    fi
  done
) 9>&- &
WATCH=$!
wait $PID; RC=$?
# 6. TEARDOWN
kill $WATCH 2>/dev/null; wait $WATCH 2>/dev/null
for i in $(seq 60); do g=$(cat "$GTT"); [ "$g" -lt $((2*1024*1024*1024)) ] && break; sleep 1; done
[ "$g" -lt $((2*1024*1024*1024)) ] || echo "WARN: GTT still $g after 60 s"
kill $SAMPLER 2>/dev/null; wait $SAMPLER 2>/dev/null
journalctl -k --since "$STARTED" 2>&1 | grep -Ei 'amdgpu|reset|oom' > "$OUT/kernel.txt" || true
[ -s "$OUT/kernel.txt" ] || echo "(no amdgpu/reset/oom lines, or journal not permitted)" >> "$OUT/kernel.txt"
exec 9>&-
read -r PEAK MINAV < <(awk 'NR==1{p=$2;m=$4}{if($2>p)p=$2;if($4<m)m=$4}END{print p+0,m+0}' "$OUT/mem.tsv")
CONT=0; [ -e "$OUT/contention" ] && CONT=1
status "$STEP" "$OUT" "$STARTED" "$RC" "$CONT" "$PEAK" "$MINAV" "payload finished"
[ "$CONT" = 1 ] && exit 76
exit "$RC"
