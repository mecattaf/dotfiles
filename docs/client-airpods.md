# AirPods on the Zenbook

Start with [the host file](../hosts/client/airpods-pods.nix), [pods](../pkgs/pods/default.nix), [Voxtype with OpenVINO](../pkgs/voxtype-openvino/default.nix) and [airpods-doctor](../pkgs/airpods-doctor/airpods-doctor.sh). Nothing here names an AirPods address: pods takes any paired and bonded pair.

## What runs

| Piece | What it does | Starts |
|---|---|---|
| `podsd.service` (user) | Owns the AirPods control link: battery, listening modes, ear detection, and a microphone (`pods_input.<model>`) that leaves playback on A2DP | With the graphical session. A switch does not restart it (`restartIfChanged = false`); a switch that removes it stops it |
| WirePlumber `52-airpods` | `bluetooth.autoswitch-to-headset-profile = false`: no recorder can move the AirPods to the call profile | When WirePlumber next starts. It lingers, so a logout does not restart it |
| `pods`, `airpods-doctor` | CLI and the read-only check below | By hand |
| `voxtype` (OpenVINO build) and `~/.config/voxtype/config.toml` | Whisper on the NPU from the default source, text to `$XDG_RUNTIME_DIR/voxtype/last-transcript.txt` | Not installed until `myAirpods.dictation.enable = true`. Then by hand only: no unit, no key |

One process may hold the control link. While `myAirpods.pods.enable` is true, [podpower](../hosts/client/airpods.nix) is not installed, and the F9 battery line and the F9 AirPods route read pods instead ([audio-route](../home/dot_local/bin/audio-route), [imagine-audio-control](../home/dot_local/bin/imagine-audio-control)). `bluez5.codecs` stays unset. Calls and recorders get pods' microphone; the call profile (HFP) is no longer chosen for them.

pods offers its microphone only while a bud is worn and the AirPods have answered its microphone request. Without it F9 still lists the connected AirPods, as `<name> output + <the microphone in use>`: selecting that row moves the output and leaves the microphone alone. When the microphone appears, pods makes it the default once per link and the row reads `<name> input + output`. The battery line needs only the connection.

The separate silent motion test needs exclusive access to the same link. Run it with no other owner. If podsd owns the link, defer the motion test until an attended session.

## Activate

Build and stage the client per [fleet](fleet.md). After the switch, on the Zenbook:

```sh
systemctl --user restart wireplumber     # loads autoswitch = false; audio drops for a second
systemctl --user start podsd             # later logins start it
airpods-doctor --no-mic
```

The WirePlumber restart is required: the setting is read at start-up and the user manager lingers, so logging out and in does not load it (a reboot does). A later login starts `podsd` by itself. Do not restart `podsd` while it records: the AirPods can drop off the adapter until they are reconnected (superultrainc/pods#127). A later switch that changes the unit prints `NOT restarting the following user units: podsd.service`. `dry-activate` stops before the user units, so check the new system instead: `grep X-RestartIfChanged <toplevel>/etc/systemd/user/podsd.service.d/overrides.conf` must print `X-RestartIfChanged=false`.

## Verify

Wear both AirPods, play something, then run `airpods-doctor`. It reads state, records five seconds from the pods microphone to a file it deletes, and sets nothing. The take makes podsd start the AirPods microphone, which stays on for about a minute. While the `autoswitch` step fails the doctor does not record: a take might then move the AirPods to the call profile. Each step prints one line; any `FAIL` makes the exit status 1. Addresses are masked.

| Step | PASS means |
|---|---|
| `pairing`, `connection` | BlueZ has AirPods that are paired, bonded and connected |
| `codec` | The card is on `a2dp-sink` with AAC; the line also decodes the negotiated AAC setup |
| `autoswitch` | WirePlumber runs with the setting `false` |
| `pods`, `owner` | podsd is active, its handshake named the model, and podpower is not on PATH |
| `battery`, `noise`, `ear` | pods has levels, a listening mode and in-ear state from the AirPods |
| `stem` | The AVRCP input device exists, so a single press arrives as a media key |
| `mic-default`, `microphone` | The default source is pods' node; the take is not silent and the card stayed on A2DP AAC while it recorded |

`airpods-doctor --hands` also waits 20 s for you to take one bud out, and 20 s for a long stem press. `--no-mic` skips the recording. The script cannot hear: check by ear that music stays stereo while it records. `checks.airpods-doctor` runs the same script against canned answers.

Listening modes are set with `pods set noise off|anc|transparency|adaptive`. `pods status` prints everything pods knows; `journalctl --user -u podsd` has its log.

## Dictation

Off by default. Enable the NPU first (`hardware.cpu.intel.npu.enable`): without it Voxtype falls back to GPU or CPU and says so only in its log. Then set `myAirpods.dictation.enable = true;` in [the client](../hosts/client/default.nix) and switch. Nothing starts it. Only with explicit permission to acquire the model, run `voxtype setup --download --model base.en-int8 --no-post-install`. Then check `voxtype setup npu --status`: it must show the NPU device and "openvino-whisper feature compiled in".

```sh
voxtype -v daemon                    # in one terminal; the first start compiles the model for the NPU
voxtype record start                 # in another
voxtype record stop --wait --json
cat "$XDG_RUNTIME_DIR/voxtype/last-transcript.txt"
```

A take is cut at 29 s and the language is pinned to English: on OpenVINO 2026.4 the NPU path returns empty text past 30 s and fails on automatic language detection. In the daemon log, `fell back to 'GPU'` or `'CPU'` means the NPU was not used. Change the config through `myAirpods.dictation.settings`; `checks.home-profiles` holds the limits (no unit, no hotkey, no Domicile binding, file output under `/run/user`).

## Roll back

Set both `myAirpods.dictation.enable = false;` and `myAirpods.pods.enable = false;` in [the client](../hosts/client/default.nix) and switch. That removes podsd, pods, the doctor, Voxtype and its config, and restores podpower and `autoswitch = true`. The switch stops podsd because its unit is gone, so roll back outside a take. Then `systemctl --user restart wireplumber` (a logout does not do it). To keep pods and drop only dictation, set `myAirpods.dictation.enable = false;`. Booting the previous generation does the same without a commit. pods keeps its own state in `~/.local/state/pods/`; the runtime transcript can persist across logout while the user manager lingers.

## Bump pods

Change `rev`, `hash` and `version` in [the package](../pkgs/pods/default.nix), copy upstream's `Cargo.lock` over [the vendored one](../pkgs/pods/Cargo.lock) and build `checks.pods-lock`. pods pins its Rust toolchain; the package takes the matching `rustPackages_1_NNN` from nixpkgs.
