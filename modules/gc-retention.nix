{
  config,
  lib,
  pkgs,
  ...
}:
let
  keep = 3;

  pruneGenerations = pkgs.writeShellScript "nix-gc-prune-generations" ''
    set -eu
    export PATH=${lib.makeBinPath [ pkgs.coreutils ]}:$PATH

    profile=/nix/var/nix/profiles/system
    nixenv=${config.nix.package.out}/bin/nix-env
    keep=${toString keep}

    # A test switch and a staged boot can put three different systems in use.
    booted=$(readlink -e /run/booted-system)
    running=$(readlink -e /run/current-system)
    selected=$(readlink -e "$profile")

    gens=$(
      for link in "$profile"-*-link; do
        [ -L "$link" ] || continue
        gen=''${link##*/system-}
        printf '%s\n' "''${gen%-link}"
      done | sort -rn
    )

    doomed=""
    n=0
    for gen in $gens; do
      n=$((n + 1))
      if [ "$n" -le "$keep" ]; then continue; fi
      target=$(readlink -f "$profile-$gen-link" 2>/dev/null || echo none)
      if [ "$target" = "$booted" ] || [ "$target" = "$running" ] || [ "$target" = "$selected" ]; then
        echo "nix-gc: keeping generation $gen (booted/running/selected) outside the last $keep"
        continue
      fi
      doomed="$doomed $gen"
    done

    if [ -n "$doomed" ]; then
      echo "nix-gc: deleting system generations:$doomed"
      # shellcheck disable=SC2086
      "$nixenv" --profile "$profile" --delete-generations $doomed
    else
      echo "nix-gc: nothing to prune (last $keep kept)"
    fi
  '';
in
{
  boot.loader.systemd-boot.configurationLimit = lib.mkDefault keep;

  # Age-based or delete-all sweeps would defeat offline rollback.
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "";
  };
  systemd.services.nix-gc.preStart = "${pruneGenerations}";
}
