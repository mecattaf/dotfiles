# airpods-doctor: read-only checks of the AirPods stack on the seat.
# One PASS or FAIL line per step, with the evidence. It changes no setting
# and connects nothing. Its one effect on the AirPods: the microphone step
# records from pods' source, so podsd starts the AirPods microphone for the
# take and keeps it on for about a minute after. Addresses are masked.

usage() {
  cat <<'USAGE'
Usage: airpods-doctor [--no-mic] [--hands]

  (default)  pairing, connection, codec, autoswitch, pods link, link owner,
             battery, noise mode, ear detection, stem device, microphone.
             The microphone step records 5 s from the AirPods to a temporary
             file, prints the level and deletes the file. Speak during it.
             It does not record while the autoswitch step fails.
  --no-mic   skip the recording.
  --hands    also wait 20 s each for you to take a bud out and to long-press
             a stem, and report what pods saw.

Exit status: 0 when no step failed, 1 otherwise.
USAGE
}

mic=1
hands=0
for arg in "$@"; do
  case "$arg" in
    --no-mic) mic=0 ;;
    --hands) hands=1 ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      exit 64
      ;;
  esac
done

aap_uuid=74ec2172-0bad-4d01-8f77-997b2be0722a
fails=0
mask() { sed -E 's/([0-9A-Fa-f]{2}[:_]){5}[0-9A-Fa-f]{2}/XX:XX:XX:XX:XX:XX/g'; }
pass() { printf 'PASS  %-11s %s\n' "$1" "$2" | mask; }
fail() {
  printf 'FAIL  %-11s %s\n' "$1" "$2" | mask
  fails=$((fails + 1))
}
skip() { printf 'SKIP  %-11s %s\n' "$1" "$2"; }

tmp=""
cleanup() { if [ -n "$tmp" ]; then rm -f -- "$tmp"; fi; }
trap cleanup EXIT

# ── 1. pairing: what pods 1.0.7+ requires before it touches a device ────────
objects=$(busctl --system --json=short call org.bluez / \
  org.freedesktop.DBus.ObjectManager GetManagedObjects 2>/dev/null || true)
device=$(jq -c --arg uuid "$aap_uuid" '
  [ .data[0] // {} | to_entries[]
    | select(.value["org.bluez.Device1"] != null)
    | { path: .key } + (.value["org.bluez.Device1"] | {
        alias: (.Alias.data // "?"),
        address: (.Address.data // ""),
        modalias: (.Modalias.data // "?"),
        paired: (.Paired.data // false),
        bonded: (if .Bonded == null then "absent" else .Bonded.data end),
        connected: (.Connected.data // false),
        uuids: (.UUIDs.data // []) })
    | select(.uuids | index($uuid)) ]
  | sort_by(.connected | not) | .[0] // empty' <<<"${objects:-{\}}" 2>/dev/null || true)

if [ -z "$device" ]; then
  fail pairing "BlueZ lists no device with the AAP service ($aap_uuid)"
  address=""
  path=""
  connected=false
else
  address=$(jq -r .address <<<"$device")
  path=$(jq -r .path <<<"$device")
  connected=$(jq -r .connected <<<"$device")
  evidence=$(jq -r '"\(.alias), \(.modalias), paired \(.paired), bonded \(.bonded)"' <<<"$device")
  if jq -e '.paired and .bonded != false' <<<"$device" >/dev/null; then
    pass pairing "$evidence"
  else
    fail pairing "$evidence (pods ignores a pair that is not paired and bonded)"
  fi
fi

# ── 2. connection ────────────────────────────────────────────────────────────
if [ "$connected" = true ]; then
  pass connection "BlueZ reports the AirPods connected"
else
  fail connection "not connected: put the AirPods in; the steps below need them"
fi

# ── 3. codec: A2DP with AAC, and what the pair agreed for it ─────────────────
bluez_nodes() {
  pw-dump 2>/dev/null | jq -r --arg address "$address" '
    .[] | select(.type == "PipeWire:Interface:Node") | .info.props
    | select($address != "" and
        ((."api.bluez5.address" // "") | ascii_upcase | gsub("_"; ":")) == ($address | ascii_upcase))
    | "\(."node.name") profile=\(."api.bluez5.profile") codec=\(."api.bluez5.codec")"' 2>/dev/null || true
}
nodes=$(bluez_nodes)
transport=$(jq -r --arg path "$path" '
  [ .data[0] // {} | to_entries[] | .value["org.bluez.MediaTransport1"]
    | select(. != null and .Device.data == $path) ][0]
  | if . == null then "no A2DP transport"
    elif .Codec.data != 2 then "transport codec id \(.Codec.data) (2 is AAC)"
    else (.Configuration.data) as $c
      | "AAC \(if ($c[0] / 128 | floor) == 1 then "MPEG-2" else "MPEG-4" end) LC"
        + ", \(if ($c[2] / 128 | floor) == 1 then "48" elif ($c[1] % 2) == 1 then "44.1" else "other" end) kHz"
        + ", VBR \(if $c[3] >= 128 then "yes" else "no" end)"
        + ", bitrate cap \(($c[3] % 128) * 65536 + $c[4] * 256 + $c[5])"
    end' <<<"${objects:-{\}}" 2>/dev/null || echo "transport not read")
codec_ok() {
  grep -q 'profile=a2dp-sink codec=aac$' <<<"$nodes" && ! grep -q 'profile=headset' <<<"$nodes"
}
if codec_ok; then
  pass codec "$(tr '\n' ' ' <<<"$nodes")| $transport"
else
  fail codec "want one node with profile=a2dp-sink codec=aac; got: $(tr '\n' ' ' <<<"${nodes:-none}")| $transport"
fi

# ── 4. autoswitch: no recorder may move the AirPods to the call profile ──────
# A start-up setting: WirePlumber reads it when it starts, and with lingering
# it outlives a logout.
autoswitch=$(wpctl settings bluetooth.autoswitch-to-headset-profile 2>&1 | tr '\n' ' ' || true)
if grep -q 'Value: false' <<<"$autoswitch"; then
  autoswitch_off=1
  pass autoswitch "bluetooth.autoswitch-to-headset-profile: $autoswitch"
else
  autoswitch_off=0
  fail autoswitch "bluetooth.autoswitch-to-headset-profile is not false: ${autoswitch}(systemctl --user restart wireplumber loads the new value; a logout does not)"
fi

# ── 5. pods: the AAP handshake, read through the daemon ──────────────────────
unit=$(systemctl --user is-active podsd.service 2>/dev/null || true)
status=$(pods status 2>/dev/null || true)
state() { jq -r "$1" <<<"${status:-{\}}" 2>/dev/null || true; }
linked=$(state '.connected // false')
if [ -z "$status" ]; then
  fail pods "podsd.service is ${unit:-unknown} and pods status gave no answer"
elif [ "$linked" = true ] && [ "$(state '.model_int // 0')" != 0 ]; then
  pass pods "podsd ${unit:-unknown}; link up; $(state '"\(.model_name) (\(.model_number)), dictation channel \(.mic_dictation // "?")"')"
else
  fail pods "podsd ${unit:-unknown}; $(state '"connected \(.connected), model \(.model_name // "") (\(.model_number // "")), model_int \(.model_int // 0)"')"
fi

# ── 6. owner: one process on the control link ────────────────────────────────
if owner=$(command -v podpower 2>/dev/null); then
  fail owner "podpower is on PATH ($owner): it opens the same link as pods"
else
  pass owner "no podpower on PATH"
fi

# ── 7. battery ───────────────────────────────────────────────────────────────
battery=$(state '[ { name: "left", bud: .left }, { name: "right", bud: .right }, { name: "case", bud: .case } ]
  | map(.name + " "
      + (if .bud.available == true and .bud.level >= 0 then "\(.bud.level)%" else "--" end)
      + (if .bud.charging == true then "+" else "" end))
  | join(", ")')
if [ "$linked" = true ] && [ "$(state '[.left, .right] | map(select(.available == true and .level >= 0 and .level <= 100)) | length')" != 0 ]; then
  pass battery "$battery (+ is charging; a worn pair does not report its case)"
else
  fail battery "no bud reports a level: ${battery:-no state}"
fi

# ── 8. noise: the mode the AirPods report (nothing is set here) ──────────────
noise=$(state '"mode \(["off", "anc", "transparency", "adaptive"][.noise_mode] // "unknown") (\(.noise_mode)); supports adaptive \(.supports_adaptive), conversation awareness \(.supports_conversational_awareness), one-bud ANC \(.supports_one_bud_anc), off \(.supports_noise_off)"')
if [ "$linked" = true ] && [ "$(state '.supports_noise_control == true and (.noise_mode | IN(0, 1, 2, 3))')" = true ]; then
  pass noise "$noise"
else
  fail noise "no listening mode from the AirPods: ${noise:-no state}"
fi

# ── 9. ear: in-ear state per bud ─────────────────────────────────────────────
ears=$(state '"left \(if .left.in_ear then "in" else "out" end), right \(if .right.in_ear then "in" else "out" end), policy \(["off", "one", "both"][.ear_detection_behavior] // .ear_detection_behavior)"')
worn=$(state '.left.in_ear == true or .right.in_ear == true')
if [ "$linked" = true ] && [ "$worn" = true ]; then
  pass ear "$ears"
else
  fail ear "no bud is reported in an ear: ${ears:-no state}"
fi

# ── 10. stem: the key device BlueZ makes for a single press ──────────────────
avrcp=$(awk -F'"' '/^N: Name=.*\(AVRCP\)/ { name = $2 }
  /^H: Handlers=/ { if (name != "") { sub(/^H: Handlers=/, ""); print name " [" $0 "]"; name = "" } }
  /^$/ { name = "" }' "${AIRPODS_DOCTOR_INPUT_DEVICES:-/proc/bus/input/devices}" 2>/dev/null | tr '\n' ' ' || true)
if [ -n "$avrcp" ]; then
  pass stem "single press arrives as a media key on: $avrcp"
else
  fail stem "no (AVRCP) input device: a single press reaches nothing"
fi

# ── 11. hands: what pods sees when Tom acts (optional) ───────────────────────
# Prints "before -> after" when the filtered state changes within the time.
wait_change() {
  local filter=$1 seconds=$2 first="" line
  while IFS= read -r line; do
    if [ -z "$first" ]; then
      first=$line
    elif [ "$line" != "$first" ]; then
      printf '%s -> %s' "$first" "$line"
      return 0
    fi
  done < <(timeout "$seconds" pods watch 2>/dev/null | jq --unbuffered -c "$filter" 2>/dev/null)
  return 1
}
if [ "$hands" = 1 ] && [ "$linked" = true ]; then
  echo "Take one bud out now (20 s)..." >&2
  if change=$(wait_change '[.left.in_ear, .right.in_ear]' 20); then
    pass ear-change "in-ear [left, right] $change"
  else
    fail ear-change "no in-ear change in 20 s"
  fi
  echo "Put it back, then long-press a stem (20 s)..." >&2
  if change=$(wait_change '.noise_mode' 20); then
    pass stem-long "listening mode $change (0 off, 1 anc, 2 transparency, 3 adaptive)"
  else
    fail stem-long "no listening mode change in 20 s"
  fi
elif [ "$hands" = 1 ]; then
  fail ear-change "not run: pods has no link"
  fail stem-long "not run: pods has no link"
fi

# ── 12. microphone over AACP while playback stays on A2DP AAC ────────────────
source=$(state '.mic_source // ""')
default=$(wpctl inspect @DEFAULT_AUDIO_SOURCE@ 2>/dev/null | sed -n 's/.*node\.name = "\(.*\)".*/\1/p' | head -n 1 || true)
if [ -n "$source" ] && [ "$default" = "$source" ]; then
  pass mic-default "the default source is $source"
else
  fail mic-default "pods source '${source:-none}', default source '${default:-none}' (voxtype records the default)"
fi

if [ "$mic" = 0 ]; then
  skip microphone "--no-mic"
elif [ "$autoswitch_off" = 0 ]; then
  # With autoswitch on, a take might move the card to the call profile.
  fail microphone "not run: autoswitch is on (see the autoswitch step)"
elif [ -z "$source" ]; then
  fail microphone "not run: pods offers no source (mic state: $(state '.mic // "?"'), setting: $(state '.microphone // "?"'); pods offers it only while a bud is worn)"
else
  tmp=$(mktemp --tmpdir="${XDG_RUNTIME_DIR:-/tmp}" airpods-doctor.XXXXXX.wav)
  echo "Recording 5 s from $source. Speak now..." >&2
  timeout --signal=INT 5 pw-record --target "$source" --rate 16000 --channels 1 --format s16 "$tmp" 2>/dev/null &
  recorder=$!
  sleep 3
  during=$(pods status 2>/dev/null | jq -r '.mic // "?"' 2>/dev/null || echo "?")
  nodes=$(bluez_nodes)
  wait "$recorder" || true
  level=$(python3 -I -c '
import array, math, sys, wave
try:
    with wave.open(sys.argv[1]) as w:
        rate = w.getframerate()
        samples = array.array("h", w.readframes(w.getnframes()))
except (wave.Error, EOFError, OSError) as error:
    print("0 unreadable recording: %s" % error)
    sys.exit(0)
peak = max(map(abs, samples), default=0)
rms = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0
db = lambda v: "%.1f dBFS" % (20 * math.log10(v / 32768)) if v else "silent"
print("%d %d Hz, %.1f s, peak %s, rms %s" % (peak, rate, len(samples) / rate, db(peak), db(rms)))
' "$tmp" 2>/dev/null || echo "0 level not computed")
  rm -f -- "$tmp"
  tmp=""
  peak=${level%% *}
  evidence="${level#* }; pods mic state '$during'; $(tr '\n' ' ' <<<"${nodes:-no bluez node}")"
  # Below about 100 of 32768 the take is silence (the 10 Dec symptom).
  if [ "$peak" -ge 100 ] && codec_ok; then
    pass microphone "$evidence"
  else
    fail microphone "$evidence (want a peak above -50 dBFS and profile=a2dp-sink codec=aac)"
  fi
  echo "pods keeps the AirPods microphone on for about a minute after a take." >&2
fi

if [ "$fails" -gt 0 ]; then
  echo "$fails step(s) failed." >&2
  exit 1
fi
