# Empty scratch and collect garbage, but only while nothing uses the box.
#
# Busy means: an active microVM unit, a Nix build, a process working inside
# scratch, a mount inside scratch, or a file in scratch changed in the last
# hour. Then this prints why and exits 0. Models are never touched.
#
# A home directory itself does not count as working there: tom's user services
# and the console login shell always sit in it. Neither does a service whose
# /tmp is private (llama-swap), nor a leftover whose directory is gone.
#
# tests/strix-scratch/purge-test.sh sets the two variables.
root=${STRIX_PURGE_ROOT:-/persist/scratch}
minutes=${STRIX_PURGE_MINUTES:-60}

# Where scratch is visible: through its own path, and through the bind mounts.
tops=("$root")
if [ "$root" = /persist/scratch ]; then
  tops+=(/tmp /var/tmp /home /var/lib/microvms)
fi

busy() {
  echo "strix-purge: busy, nothing purged: $1"
  exit 0
}

for d in tmp var-tmp home microvms coredump; do
  if [ ! -d "$root/$d" ]; then
    echo "strix-purge: $root/$d is missing; nothing purged" >&2
    exit 1
  fi
done

units=$(systemctl list-units --plain --no-legend \
  --state=active,activating,reloading,deactivating \
  'vm-*.service' 'vm-*.scope' 'microvm@*.service')
[ -z "$units" ] || busy "unit ${units%% *} is active"

if builders=$(pgrep -G nixbld); then
  busy "a Nix build runs (pid ${builders%%$'\n'*})"
fi

while read -r target; do
  for top in "${tops[@]}"; do
    case "$target" in "$top"/*) busy "$target is a mount" ;; esac
  done
done < <(findmnt -rno TARGET)

for proc in /proc/[0-9]*; do
  cwd=$(readlink "$proc/cwd" 2>/dev/null) || continue
  case "$cwd" in *' (deleted)') continue ;; esac
  for top in "${tops[@]}"; do
    case "$cwd" in "$top" | "$top"/*) ;; *) continue ;; esac
    # Its own private /tmp is not this one.
    [ "$(stat -Lc %d:%i "$proc/root$top" 2>/dev/null)" = "$(stat -Lc %d:%i "$top")" ] || continue
    rest=${cwd#"$top"}
    if [ "$top" = /home ] || [[ "$rest" == /home/* ]]; then
      rest=${rest#/home}
      case "${rest#/}" in */*) ;; *) continue ;; esac
    fi
    busy "pid ${proc#/proc/} works in $cwd"
  done
done

# systemd-private-*: the private /tmp of running services; kept below too.
fresh=$(find "$root" -name 'systemd-private-*' -prune -o \
  -type f -cmin "-$minutes" -print -quit) || busy "scratch changes while it is read"
[ -z "$fresh" ] || busy "$fresh changed in the last $minutes minutes"

for d in tmp var-tmp microvms coredump; do
  find "$root/$d" -mindepth 1 -maxdepth 1 ! -name 'systemd-private-*' -exec rm -rf -- {} +
done
# Keep each home directory itself: its owner and mode are declared elsewhere.
find "$root/home" -mindepth 2 -maxdepth 2 -exec rm -rf -- {} +
echo "strix-purge: $root emptied"

systemctl restart home-manager-tom.service
# restart, not start: the unit stays active after its run at boot.
systemctl restart nix-gc.service
