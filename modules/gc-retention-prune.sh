# Runs before nix-gc (gc-retention.nix): delete system generations beyond the
# newest GC_KEEP, except those that are booted, running or selected.
# GC_PROFILE, GC_NIX_ENV and GC_KEEP come from the unit; GC_RUN is for the test.
set -eu

run=${GC_RUN:-/run}

# A generation can wrap the system it starts (deploy-rs's activatable-* paths),
# so compare the directory that holds `init`, not the store path of the link.
system_of() {
  init=$(readlink -e "$1/init") && dirname "$init"
}

# A test switch and a staged boot can put three different systems in use.
booted=$(system_of "$run/booted-system")
running=$(system_of "$run/current-system")
selected=$(system_of "$GC_PROFILE")

gens=$(
  for link in "$GC_PROFILE"-*-link; do
    [ -L "$link" ] || continue
    gen=${link#"$GC_PROFILE"-}
    printf '%s\n' "${gen%-link}"
  done | sort -rn
)

doomed=""
n=0
for gen in $gens; do
  n=$((n + 1))
  if [ "$n" -le "$GC_KEEP" ]; then continue; fi
  target=$(system_of "$GC_PROFILE-$gen-link") || target=none
  if [ "$target" = "$booted" ] || [ "$target" = "$running" ] || [ "$target" = "$selected" ]; then
    echo "nix-gc: keeping generation $gen (booted/running/selected) outside the last $GC_KEEP"
    continue
  fi
  doomed="$doomed $gen"
done

if [ -n "$doomed" ]; then
  echo "nix-gc: deleting system generations:$doomed"
  # shellcheck disable=SC2086
  "$GC_NIX_ENV" --profile "$GC_PROFILE" --delete-generations $doomed
else
  echo "nix-gc: nothing to prune (last $GC_KEEP kept)"
fi
