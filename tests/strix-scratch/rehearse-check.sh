#!/usr/bin/env bash
# Check the machine rehearse.sh booted. Run it on the NAS: tom's own key logs
# in through the Strix, as it would on the real host.
#
#   rehearse-check.sh first    layout, services, purge guards; leaves markers
#   rehearse-check.sh reboot   reboot the guest and wait for it
#   rehearse-check.sh second   scratch is empty, the rest survived
#   rehearse-check.sh purge    strix-purge on the idle guest
set -uo pipefail
known=$(mktemp)
trap 'rm -f "$known"' EXIT
guest() {
  ssh -J strix-coordinator -p 2299 -o BatchMode=yes -o ConnectTimeout=10 \
    -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$known" -o LogLevel=ERROR \
    tom@127.0.0.1 "$@"
}
layout='set -x
nmcli -g NAME,DEVICE connection show --active; ip -4 -br addr
systemctl is-system-running --wait
uname -r; readlink /run/current-system; cat /etc/machine-id
systemctl --failed --no-legend --plain
sudo btrfs subvolume list -t /persist
findmnt -t btrfs,tmpfs -o TARGET,SOURCE,OPTIONS | cut -c1-170
findmnt /tmp; stat -c "%a %U %n" /tmp /var/tmp /home /home/tom /var/lib/private /var/lib/microvms /var/lib/systemd/coredump
journalctl -b -u scratch-reset -u nix-gc -u home-manager-tom --no-pager -o cat | tail -40
sudo nft list chain inet nixos-fw input-allow
sudo ss -tlnp | grep -v 127.0.0
pgrep -a gnome-keyring; grep -c gnome_keyring /etc/pam.d/login
ls -la ~ | head -20'
case "${1:-}" in
purge)
  # The hour's wait is shortened; everything else is the unit as declared.
  guest 'mkdir -p ~/.cache/work && echo a > ~/.cache/work/f && echo a > /tmp/f && sleep 4
    sudo systemctl set-environment STRIX_PURGE_MINUTES=0.05
    sudo systemctl start strix-purge; rc=$?
    sudo systemctl unset-environment STRIX_PURGE_MINUTES
    journalctl -b -u strix-purge -u nix-gc --no-pager -o cat | tail -12
    ls -la /tmp ~; ls /persist/marker /var/lib/local-models/marker
    systemctl --failed --no-legend --plain
    [ $rc = 0 ] && [ ! -e /tmp/f ] && [ ! -e ~/.cache/work ] && [ -L ~/.bashrc ] &&
      echo "PASS: purged while idle"'
  ;;
first)
  guest "$layout
    echo a > /tmp/marker; echo a > ~/marker; echo a > /var/tmp/marker
    echo a | sudo tee /persist/marker /var/lib/local-models/marker >/dev/null
    sudo systemctl start local-fs.target multi-user.target scratch-reset.service; sleep 2
    ls -la /tmp/marker ~/marker
    sudo systemctl start strix-purge; journalctl -b -u strix-purge --no-pager -o cat | tail -3
    ls /tmp/marker"
  ;;
reboot)
  before=$(guest cat /proc/sys/kernel/random/boot_id) || exit 1
  guest sudo systemctl reboot
  for _ in $(seq 90); do
    sleep 2
    now=$(guest cat /proc/sys/kernel/random/boot_id 2>/dev/null) || continue
    [ "$now" = "$before" ] || { echo "rebooted: $before -> $now" && exit 0; }
  done
  echo "the guest did not come back" >&2
  exit 1
  ;;
second)
  guest "$layout"'
    rc=0
    for f in /tmp/marker ~/marker /var/tmp/marker; do [ ! -e "$f" ] || { echo "FAIL: $f is still there"; rc=1; }; done
    for f in /persist/marker /var/lib/local-models/marker; do [ -e "$f" ] || { echo "FAIL: $f is gone"; rc=1; }; done
    [ $rc = 0 ] && echo "PASS: scratch emptied, persist and models kept"
    exit $rc' 2>&1
  ;;
*)
  sed -n '2,9s/^# \{0,1\}//p' "$0"
  exit 2
  ;;
esac
