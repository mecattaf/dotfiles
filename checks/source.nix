{
  pkgs,
  self,
  lib,
}:
{
  flake-lock = pkgs.runCommand "flake-lock" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    python3 ${../tests/flake-lock/check.py} ${../flake.lock} \
      --held nixpkgs-kernel=${baseNameOf (import ../flake.nix).inputs.nixpkgs-kernel.url}
    touch "$out"
  '';

  nixos-only =
    let
      # The sweep reads its own source. Split the retired names in patterns and fixtures.
      retiredPlatformPattern = lib.concatStringsSep "|" [
        ("fed" + "ora")
        ("rpm-o" + "stree")
        ("(^|[^[:alnum:]_])(d" + "nf|c" + "opr)([^[:alnum:]_]|$)")
        ("(^|[^[:alnum:]_])boot" + "c([^[:alnum:]_]|$)")
        ("yum.repos." + "d")
        ("harness" + "RPM")
        ("chez" + "moi")
        ("(^|[^[:alnum:]_])(lib)?k" + "run")
        ("tom@" + "bridge")
        ("/usr/share/backgrounds/" + "harness")
        ("osConfig" + "[[:space:]]*\\?[[:space:]]*null")
      ];
      patternSelfTest = {
        hit = [
          ("sudo d" + "nf install x")
          ("c" + "opr enable y")
        ];
        miss = [ ("--d" + "nFVJO: 166") ];
      };
    in
    pkgs.runCommand "nixos-only"
      {
        nativeBuildInputs = [ pkgs.ripgrep ];
      }
      ''
        for line in ${lib.escapeShellArgs patternSelfTest.hit}; do
          printf '%s\n' "$line" | rg --ignore-case --quiet '${retiredPlatformPattern}' \
            || { echo "pattern self-test: no match for: $line" >&2; exit 1; }
        done
        for line in ${lib.escapeShellArgs patternSelfTest.miss}; do
          if printf '%s\n' "$line" | rg --ignore-case --quiet '${retiredPlatformPattern}'; then
            echo "pattern self-test: false match for: $line" >&2
            exit 1
          fi
        done
        if rg --ignore-case --line-number \
          --glob '!go.sum' --glob '!**/secrets/*.age' --glob '!**/docs/**/*.md' \
          '${retiredPlatformPattern}' ${self}; then
          echo "retired platform residue found in the canonical NixOS tree" >&2
          exit 1
        fi
        touch "$out"
      '';

  deadnix = pkgs.runCommand "deadnix" { } ''
    ${pkgs.deadnix}/bin/deadnix --fail --no-lambda-pattern-names \
      ${../flake.nix} ${./.} ${../lib} ${../modules} ${../hosts} ${../profiles} ${../overlays} ${../pkgs/default.nix} ${../home} > $out 2>&1 \
      || (cat $out; exit 1)
  '';

  packages-host-drv = import ../tests/packages-host-drv {
    inherit pkgs self lib;
  };

  shell-launchers = pkgs.runCommand "shell-launchers" { } ''
    ${pkgs.shellcheck}/bin/shellcheck \
      ${../home/dot_local/bin/floor-tell} \
      ${../home/dot_local/bin/theme} \
      ${../home/dot_local/bin/runtime-test}
    touch "$out"
  '';
}
