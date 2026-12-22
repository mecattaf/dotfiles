{
  pkgs,
  self,
  lib,
}:
{
  pods-lock = pkgs.runCommand "pods-lock-check" { } ''
    cmp ${
      self.packages.${pkgs.stdenv.hostPlatform.system}.pods.src
    }/Cargo.lock ${../pkgs/pods/Cargo.lock}
    touch "$out"
  '';

  airpods-doctor = import ../tests/airpods-doctor { inherit pkgs; };

  audio-controls = pkgs.runCommand "audio-controls" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    export PYTHONDONTWRITEBYTECODE=1
    export AUDIO_ROUTE_SCRIPT=${../home/dot_local/bin/audio-route}
    export AUDIO_CONTROL_SCRIPT=${../home/dot_local/bin/imagine-audio-control}
    python3 -m unittest discover -s ${../tests/audio-control} -v
    touch "$out"
  '';

  domicile-config =
    self.nixosConfigurations.client.config.programs.domicilePhysical.checkedConfigPackage;

  desktop-fixtures =
    pkgs.runCommand "desktop-fixtures"
      {
        nativeBuildInputs = [ pkgs.python3 ];
        src = lib.fileset.toSource {
          root = ../.;
          fileset = lib.fileset.unions [
            ../home/dot_config/kitty/agency_editor.py
            ../home/dot_config/kitty/agency_editor_watch.py
            ../home/dot_local/bin/domicile-perf
            ../home/dot_local/bin/domicile-route
            ../modules/domicile-session/recover.py
            ../tests/domicile-perf
            ../tests/domicile-session
            ../tests/dsh-editor/test_kitty_editor.py
          ];
        };
      }
      ''
        cd "$src"
        python3 -B -m unittest \
          tests/domicile-perf/test_perf.py \
          tests/domicile-session/test_routes.py \
          tests/dsh-editor/test_kitty_editor.py
        touch "$out"
      '';

  kitty-scrollback-title =
    let
      client = self.nixosConfigurations.client.pkgs;
    in
    pkgs.runCommand "kitty-scrollback-title" { } ''
      export HOME=$TMPDIR
      ${client.kitty}/bin/kitty +launch ${../tests/kitty-scrollback/title.py} \
        ${client.vimPlugins.kitty-scrollback-nvim}/python/kitty_scrollback_nvim.py \
        ${client.neovim-unwrapped}/bin/nvim
      touch "$out"
    '';

  domicile-greetd-guard =
    let
      words = lib.splitString " " self.nixosConfigurations.client.config.services.greetd.settings.initial_session.command;
    in
    pkgs.runCommand "domicile-greetd-guard" { } ''
      guard=${builtins.head words}
      export HOME=$TMPDIR/home XDG_STATE_HOME=$TMPDIR/state
      printf '#!/bin/sh\necho session\n' > s; printf '#!/bin/sh\necho rescue "$@"\n' > r
      chmod +x s r
      run() { "$guard" ./s ./r -l 2>/dev/null; }
      hand() { "$guard" --handoff ./r -l 2>/dev/null; }
      [ -z "$(hand)" ]; hand; [ ! -e "$XDG_STATE_HOME/domicile/greetd-starts" ]
      [ "$(run)" = session ]; [ -z "$(hand)" ]; [ "$(run)" = session ]
      [ "$(run)" = session ]
      [ "$(run)" = "rescue -l" ]; [ "$(run)" = "rescue -l" ]
      [ "$(hand)" = "rescue -l" ]
      sed -i 's/ [0-9]*$/ 1/' "$XDG_STATE_HOME/domicile/greetd-starts"
      [ -z "$(hand)" ]; [ "$(run)" = session ]
      sed -i 's/^[^ ]* / otherboot /' "$XDG_STATE_HOME/domicile/greetd-starts"
      [ "$(run)" = session ]; [ "$(run)" = session ]
      [ "$(run)" = session ]; [ "$(run)" = "rescue -l" ]
      if "$guard" ./s 2>/dev/null; then exit 1; fi
      if "$guard" --handoff 2>/dev/null; then exit 1; fi
      touch "$out"
    '';

  greetd-user-class = import ../tests/greetd-user-class {
    inherit pkgs;
    client = self.nixosConfigurations.client.config;
  };

  zenbook-duo-daemon-lock =
    let
      daemon = self.nixosConfigurations.client.config.services.zenbook-duo-daemon.package;
    in
    pkgs.runCommand "zenbook-duo-daemon-lock-check" { } ''
      cmp ${daemon.src}/Cargo.lock ${../pkgs/zenbook-duo-daemon.Cargo.lock}
      touch "$out"
    '';

  hc-station =
    pkgs.runCommand "hc-station"
      {
        nativeBuildInputs = [
          pkgs.bash
          pkgs.python3
          pkgs.coreutils
        ];
        DOTFILES_BIN = ../home/dot_local/bin;
      }
      ''
        export HOME="$TMPDIR/home"
        export PYTHONDONTWRITEBYTECODE=1
        mkdir -p "$HOME"
        python3 -m unittest discover -s ${../tests/hc-station} -p 'test_*.py' -v
        python3 -m unittest discover -s ${../tests/domicile-terminal} -p 'test_*.py' -v
        touch "$out"
      '';

  downloads-mirror =
    let
      fixtureSsh = pkgs.writeShellScriptBin "ssh" ''
        exec ${pkgs.python3}/bin/python3 "$DOWNLOADS_MIRROR_FIXTURE_SSH" "$@"
      '';
      fixtureMirror = pkgs.downloads-mirror.override { openssh = fixtureSsh; };
    in
    pkgs.runCommand "downloads-mirror"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.rsync
        ];
      }
      ''
        export PYTHONDONTWRITEBYTECODE=1
        export DOWNLOADS_MIRROR_SCRIPT=${../pkgs/downloads-mirror/downloads-mirror.py}
        export DOWNLOADS_MIRROR_BINARY=${pkgs.lib.getExe pkgs.downloads-mirror}
        export DOWNLOADS_MIRROR_FIXTURE_BINARY=${pkgs.lib.getExe fixtureMirror}
        export DOWNLOADS_SYSTEMD_ANALYZE=${pkgs.systemd}/bin/systemd-analyze
        export DOWNLOADS_SYSTEMD_USER_UNITS=${pkgs.systemd}/example/systemd/user
        export DOWNLOADS_MIRROR_PATH_UNIT=${
          self.nixosConfigurations.client.config.home-manager.users.tom.xdg.configFile."systemd/user/downloads-mirror-watch.path".source
        }
        export DOWNLOADS_MIRROR_SERVICE_UNIT=${
          self.nixosConfigurations.client.config.home-manager.users.tom.xdg.configFile."systemd/user/downloads-mirror-notify.service".source
        }
        python3 -m unittest discover -s ${../tests/downloads-mirror} -p 'test_*.py' -v
        touch "$out"
      '';
}
