#!/usr/bin/env bash
# Fake profile trees and a fake nix-env for modules/gc-retention-prune.sh.
# Run: ~/.local/bin/runtime-test -- bash tests/gc-retention/test.sh
set -euo pipefail

script=$(readlink -f "$(dirname "$0")/../../modules/gc-retention-prune.sh")
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT

cat >"$root/nix-env" <<'SH'
#!/usr/bin/env bash
echo "$*" >>"$NIX_ENV_LOG"
SH
chmod +x "$root/nix-env"

# A plain system holds init itself; a wrapped one links to another system's.
system() { mkdir -p "$1"; : >"$1/init"; }
wrap() { mkdir -p "$1"; ln -s "$2/init" "$1/init"; }

fresh() {
  rm -rf "$root/t"
  mkdir -p "$root/t/profiles" "$root/t/run"
  : >"$root/log"
}
gen() { ln -s "$root/t/$2" "$root/t/profiles/system-$1-link"; }
in_use() { # booted running selected-generation
  ln -s "$root/t/$1" "$root/t/run/booted-system"
  ln -s "$root/t/$2" "$root/t/run/current-system"
  ln -s "system-$3-link" "$root/t/profiles/system"
}
prune() {
  GC_PROFILE="$root/t/profiles/system" GC_RUN="$root/t/run" GC_KEEP=3 \
    GC_NIX_ENV="$root/nix-env" NIX_ENV_LOG="$root/log" bash "$script" >"$root/out"
}
expect() { # what, expected nix-env calls
  if [ "$(cat "$root/log")" != "$2" ]; then
    printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$(cat "$root/log")"
    exit 1
  fi
  echo "ok   $1"
}
delete="--profile $root/t/profiles/system --delete-generations"

# The Zenbook of 2026-12-30 with more staged on top: 54 is a deploy-rs wrapper
# around the running system, 50 is booted, 51 and 56 never ran.
fresh
for s in s50 s51 s54 s56 s57 s58 s59; do system "$root/t/$s"; done
wrap "$root/t/w54" "$root/t/s54"
gen 50 s50 && gen 51 s51 && gen 54 w54 && gen 56 s56
gen 57 s57 && gen 58 s58 && gen 59 s59
in_use s50 s54 59
prune
expect "wrapped running and booted generations stay, never-used ones go" "$delete 56 51"
grep -q 'keeping generation 54 ' "$root/out"
grep -q 'keeping generation 50 ' "$root/out"

# The selected generation can be older than the newest three.
fresh
for s in s1 s2 s3 s4 s5; do system "$root/t/$s"; gen "${s#s}" "$s"; done
in_use s5 s5 1
prune
expect "the selected generation stays" "$delete 2"

# Numeric order, not lexical: 9 is older than 10.
fresh
for s in s8 s9 s10 s11; do system "$root/t/$s"; gen "${s#s}" "$s"; done
in_use s11 s11 11
prune
expect "generations sort by number" "$delete 8"

fresh
for s in s1 s2 s3; do system "$root/t/$s"; gen "${s#s}" "$s"; done
in_use s3 s3 3
prune
expect "three or fewer: nothing deleted" ""

# Not knowing what is booted must stop the prune, not widen it.
fresh
for s in s1 s2 s3 s4 s5; do system "$root/t/$s"; gen "${s#s}" "$s"; done
in_use s5 s5 5
rm "$root/t/run/booted-system"
if prune; then echo "FAIL ran without a booted system"; exit 1; fi
expect "unknown booted system: refuses" ""
