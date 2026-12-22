{
  pkgs,
  self,
  inputs,
}:
{
  claude-settings = pkgs.runCommand "claude-settings" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    export CLAUDE_SETTINGS_MODULE=${../home/claude-settings.py}
    python3 ${../tests/claude-settings/test_settings.py}
    touch "$out"
  '';

  claude-capacity = pkgs.runCommand "claude-capacity" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    set -euo pipefail
    export HOME="$TMPDIR/home"
    mkdir -p "$HOME"
    CLAUDE_CAPACITY=${../home/dot_local/bin/claude-capacity} \
      python3 ${../tests/claude-capacity/test-claude-capacity.py} | tee "$TMPDIR/out"
    cp "$TMPDIR/out" $out
  '';

  claude-sessions =
    pkgs.runCommand "claude-sessions"
      {
        nativeBuildInputs = [ pkgs.python3 ];
      }
      ''
        set -euo pipefail

        export HOME="$TMPDIR/home"
        export PYTHONDONTWRITEBYTECODE=1
        export LOCAL_MODEL_ENDPOINT=${(import ../lib/local-model.nix).endpoint}
        export CLAUDE_SESSIONS_SCRIPT=${../home/dot_local/bin/claude-sessions}
        mkdir -p "$HOME"

        python3 -m unittest discover \
          -s ${../tests/claude-sessions} \
          -p 'test_*.py' \
          -v

        touch "$out"
      '';

  antigravity-accounts =
    let
      home = self.nixosConfigurations.nas.config.home-manager.users.tom;
      selected = builtins.head (
        builtins.filter (p: pkgs.lib.getName p == "antigravity-cli-accounts") home.home.packages
      );
    in
    pkgs.runCommand "antigravity-accounts"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.bash
        ];
      }
      ''
          export AGY_ACCOUNTS_SCRIPT=${../home/antigravity-accounts.sh}
          python3 ${../tests/antigravity-accounts/test_launchers.py}
          test -x ${selected}/bin/agy
          test -x ${selected}/bin/agy2
          test -x ${selected}/bin/agy3
        export AGY_ACCOUNTS_BIN=${selected}/bin
        python3 ${../tests/antigravity-accounts/check_native.py}
          touch "$out"
      '';

  seats =
    pkgs.runCommand "seats"
      {
        nativeBuildInputs = [ pkgs.python3 ];
      }
      ''
        set -euo pipefail

        export HOME="$TMPDIR/home"
        export PYTHONDONTWRITEBYTECODE=1
        export LOCAL_MODEL_ENDPOINT=${(import ../lib/local-model.nix).endpoint}
        export SEATS_SCRIPT=${../home/dot_local/bin/seats}
        mkdir -p "$HOME"

        python3 -m unittest discover \
          -s ${../tests/seats} \
          -p 'test_*.py' \
          -v

        touch "$out"
      '';

  land =
    pkgs.runCommand "land"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.rsync
        ];
      }
      ''
        set -euo pipefail
        export HOME="$TMPDIR/home"
        export PYTHONDONTWRITEBYTECODE=1
        export LOCAL_MODEL_ENDPOINT=${(import ../lib/local-model.nix).endpoint}
        export LAND_PY=${pkgs.land}/share/land/land.py
        mkdir -p "$HOME"
        python3 -m unittest discover -s ${../tests/land} -p 'test_*.py' -v
        touch "$out"
      '';

  hc-core = import ../tests/hc-core {
    inherit pkgs;
    configurations = self.nixosConfigurations;
  };

  journal-day =
    pkgs.runCommand "journal-day-tests"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.fish
        ];
        PYTHONTZPATH = "${pkgs.tzdata}/share/zoneinfo";
      }
      ''
        mkdir -p repo/home/dot_local/bin repo/home/dot_config/fish repo/tests/journal-day
        cp ${../home/dot_local/bin/journal-day} repo/home/dot_local/bin/journal-day
        cp ${../home/dot_config/fish/config.fish} repo/home/dot_config/fish/config.fish
        cp ${../tests/journal-day/test_journal_day.py} repo/tests/journal-day/test_journal_day.py
        chmod u+w,+x repo/home/dot_local/bin/journal-day
        patchShebangs repo/home/dot_local/bin/journal-day
        python3 repo/tests/journal-day/test_journal_day.py -v
        touch "$out"
      '';

  scheduled = import ../tests/scheduled {
    inherit pkgs;
    configurations = self.nixosConfigurations;
  };

  scheduled-vm = import ../tests/scheduled-vm {
    inherit inputs;
    configurations = self.nixosConfigurations;
  };
}
