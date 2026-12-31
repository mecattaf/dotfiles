#!/usr/bin/env bash
# The journal sensor stays on the local journal (#944), and tripwire-poll
# removes a marker once its condition ended (#945).
# shellcheck disable=SC2016 # the stubs expand their own variables
set -euo pipefail

sensor="${JOURNAL_SENSOR:?JOURNAL_SENSOR must be set}"
poll="${TRIPWIRE_POLL:?TRIPWIRE_POLL must be set}"
root="$(mktemp -d)"
trap 'rm -rf -- "$root"' EXIT
export FAILURE_MARKER_DIR="$root/markers"
mkdir -p "$root/bin" "$root/state" "$FAILURE_MARKER_DIR"

stub() {
  { printf '#!%s\n' "${BASH:?}"; cat; } >"$root/bin/$1"
  chmod +x "$root/bin/$1"
}
stub journalctl <<<'printf "%s\n" "$*" >>"$JOURNALCTL_LOG"'
stub logger <<<'cat >>"$LOGGER_LOG"'
stub sense <<<'echo "$SAMPLE"'
stub fire <<<'echo "episode $4" >"$FAILURE_MARKER_DIR/$TRIPWIRE_NAME"'
export PATH="$root/bin:$PATH" JOURNALCTL_LOG="$root/journalctl.log" LOGGER_LOG="$root/logger.log"
export STATE_DIRECTORY="$root/state"

# Both calls of the sensor: seeding the cursor, then reading past it.
run_sensor() { JOURNAL_KIND=coredump JOURNAL_MATCH=MESSAGE_ID=x bash "$sensor"; }
[ "$(run_sensor)" = "0 coredump" ]
echo seed >"$STATE_DIRECTORY/coredump.cursor"
[ "$(run_sensor)" = "0 coredump" ]
[ "$(wc -l <"$JOURNALCTL_LOG")" -eq 2 ]
if grep -Fq -- --merge "$JOURNALCTL_LOG"; then exit 1; fi

marker="$FAILURE_MARKER_DIR/disk"
# sample <value> <clear>: fires at 90, re-arms below 80.
sample() {
  SAMPLE="$1" TRIPWIRE_CLEAR_MARKER="$2" TRIPWIRE_NAME=disk \
    TRIPWIRE_SENSOR="$root/bin/sense" TRIPWIRE_ONFIRE="$root/bin/fire" \
    TRIPWIRE_THRESHOLD=90 TRIPWIRE_REARM=80 bash "$poll"
}

echo other >"$FAILURE_MARKER_DIR/other"
sample 95 0
test -e "$marker"
sample 85 0 # below the threshold, not yet re-armed
test -e "$marker"
sample 70 0
test ! -e "$marker"
test -e "$FAILURE_MARKER_DIR/other"
grep -Fqx 'MARKER_CLEARED=disk' "$LOGGER_LOG"

# A marker from before this rule goes on the next healthy sample.
echo stale >"$marker"
sample 70 0
test ! -e "$marker"

# An event marker waits for its age, and an empty age keeps it for good.
sample 95 86400
sample 70 86400
test -e "$marker"
touch -d '2 days ago' "$marker"
sample 70 ""
test -e "$marker"
sample 70 86400
test ! -e "$marker"
