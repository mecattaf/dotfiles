# airpods-doctor against fake tools. Run by default.nix with the doctor on PATH.
set -euo pipefail

fixtures=$1
export XDG_RUNTIME_DIR=$TMPDIR/run
export AIRPODS_DOCTOR_INPUT_DEVICES=$fixtures/input-devices
mkdir -p "$XDG_RUNTIME_DIR"

# new_case NAME BLUEZ PW-DUMP STATUS|- AUTOSWITCH DEFAULT-SOURCE AMPLITUDE
new_case() {
  DOCTOR_CASE=$TMPDIR/case-$1
  export DOCTOR_CASE
  mkdir -p "$DOCTOR_CASE"
  cp "$fixtures/bluez-$2.json" "$DOCTOR_CASE/bluez.json"
  cp "$fixtures/pw-dump-$3.json" "$DOCTOR_CASE/pw-dump.json"
  if [ "$4" != - ]; then cp "$fixtures/status-$4.json" "$DOCTOR_CASE/status.json"; fi
  cp "$fixtures/status-recording.json" "$DOCTOR_CASE/status-recording.json"
  cp "$fixtures/status-bud-out.json" "$DOCTOR_CASE/watch-0.json"
  cp "$fixtures/status-mode-changed.json" "$DOCTOR_CASE/watch-1.json"
  echo "Value: $5" >"$DOCTOR_CASE/autoswitch"
  echo "$6" >"$DOCTOR_CASE/default-source"
  echo "$7" >"$DOCTOR_CASE/amplitude"
  echo active >"$DOCTOR_CASE/unit"
}
run() {
  set +e
  out=$(airpods-doctor "$@" 2>"$DOCTOR_CASE/stderr")
  code=$?
  set -e
  printf '%s\n' "--- $(basename "$DOCTOR_CASE") $* (exit $code)" "$out"
}
expect() {
  grep -qE -- "$1" <<<"$out" || { echo "missing in $(basename "$DOCTOR_CASE"): $1" >&2; exit 1; }
}
refuse() {
  if grep -qE -- "$1" <<<"$out"; then echo "unexpected in $(basename "$DOCTOR_CASE"): $1" >&2; exit 1; fi
}
exit_is() { [ "$code" = "$1" ] || { echo "$(basename "$DOCTOR_CASE"): exit $code, want $1" >&2; exit 1; }; }
read_only() {
  [ ! -e "$DOCTOR_CASE/forbidden" ] || { cat "$DOCTOR_CASE/forbidden" >&2; exit 1; }
  [ -z "$(ls -A "$XDG_RUNTIME_DIR")" ] || { echo "a recording was left behind" >&2; exit 1; }
}

# Worn, linked, A2DP AAC, speech-level audio: every step passes.
new_case healthy connected a2dp linked false pods_input.a2618 8000
run
exit_is 0
[ "$(grep -c '^PASS' <<<"$out")" = 12 ]
refuse '^(FAIL|SKIP)'
expect '^PASS  pairing +AirPods Pro, bluetooth:v004Cp2014dF05D, paired true, bonded true$'
expect '^PASS  codec +bluez_output\.XX:XX:XX:XX:XX:XX\.1 profile=a2dp-sink codec=aac \| AAC MPEG-2 LC, 48 kHz, VBR yes, bitrate cap 262144$'
expect '^PASS  pods +podsd active; link up; AirPods Pro 2 \(A2618\), dictation channel armed$'
expect '^PASS  battery +left 85%, right 84%, case -- '
expect '^PASS  noise +mode anc \(1\); supports adaptive true'
expect '^PASS  ear +left in, right in, policy one$'
expect '^PASS  stem +single press arrives as a media key on: AirPods Pro \(AVRCP\) \[kbd event23\]'
expect '^PASS  mic-default +the default source is pods_input\.a2618$'
expect "^PASS  microphone +16000 Hz, 5\.0 s, peak -12\.2 dBFS, rms -15\.3 dBFS; pods mic state 'recording'; bluez_output\.XX:XX:XX:XX:XX:XX\.1 profile=a2dp-sink codec=aac"
refuse 'AA[:_]BB[:_]CC'
grep -qx -- '--target pods_input.a2618 --rate 16000 --channels 1 --format s16 .*airpods-doctor\..*\.wav' "$DOCTOR_CASE/pw-record-args"
read_only

# --hands reports what pods saw; --no-mic records nothing.
new_case hands connected a2dp linked false pods_input.a2618 8000
run --hands --no-mic
exit_is 0
expect '^PASS  ear-change +in-ear \[left, right\] \[true,true\] -> \[false,true\]$'
expect '^PASS  stem-long +listening mode 1 -> 2 '
expect '^SKIP  microphone +--no-mic$'
[ ! -e "$DOCTOR_CASE/pw-record-args" ]
read_only

# Paired, in the case: the link steps fail and nothing is recorded.
new_case away disconnected none idle false alsa_input.usb-Camera 8000
run
exit_is 1
expect '^PASS  pairing '
expect '^FAIL  connection '
expect '^FAIL  codec .*got: none'
expect '^PASS  autoswitch '
expect '^FAIL  pods +podsd active; connected false'
expect '^FAIL  battery '
expect '^FAIL  noise '
expect '^FAIL  ear '
expect "^FAIL  mic-default +pods source 'none', default source 'alsa_input.usb-Camera'"
expect '^FAIL  microphone +not run: pods offers no source \(mic state: idle, setting: auto; pods offers it only while a bud is worn\)$'
[ ! -e "$DOCTOR_CASE/pw-record-args" ]
read_only

# Today's setup: autoswitch on, the card in the call profile. No take: with
# autoswitch on, a recorder might move the card to the call profile.
new_case headset connected headset linked true pods_input.a2618 8000
run
exit_is 1
expect '^FAIL  codec .*profile=headset-head-unit codec=msbc'
expect '^FAIL  autoswitch .*Value: true .*restart wireplumber'
expect '^FAIL  microphone +not run: autoswitch is on '
[ ! -e "$DOCTOR_CASE/pw-record-args" ]
read_only

# Autoswitch off but the card still in the call profile: a silent take.
new_case silent connected headset linked false pods_input.a2618 0
run
exit_is 1
expect '^FAIL  codec .*profile=headset-head-unit codec=msbc'
expect '^PASS  autoswitch '
expect '^FAIL  microphone +16000 Hz, 5\.0 s, peak silent, rms silent; '
read_only

# Quiet audio on a good profile still fails; so does a pair that is not bonded.
new_case quiet unbonded a2dp linked false pods_input.a2618 50
run
exit_is 1
expect '^FAIL  pairing .*bonded false \(pods ignores'
expect '^PASS  codec '
expect '^FAIL  microphone +16000 Hz, 5\.0 s, peak -56\.3 dBFS'
read_only

# No daemon, podpower still installed, no AVRCP device.
new_case nodaemon connected a2dp - false alsa_input.usb-Camera 8000
echo inactive >"$DOCTOR_CASE/unit"
mkdir -p "$TMPDIR/old/bin"
printf '#!/bin/sh\nexit 1\n' >"$TMPDIR/old/bin/podpower"
chmod +x "$TMPDIR/old/bin/podpower"
AIRPODS_DOCTOR_INPUT_DEVICES=/dev/null PATH=$TMPDIR/old/bin:$PATH run --no-mic
exit_is 1
expect '^FAIL  pods +podsd\.service is inactive and pods status gave no answer$'
expect '^FAIL  owner +podpower is on PATH '
expect '^FAIL  stem +no \(AVRCP\) input device'
read_only

DOCTOR_CASE=$TMPDIR/case-healthy
run --frobnicate
exit_is 64
