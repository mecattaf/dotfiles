{
  pkgs,
  self,
  lib,
  inputs,
}:
{
  home-profiles =
    let
      strixHome = self.nixosConfigurations.strix-coordinator.config.home-manager.users.tom;

      clientHome = self.nixosConfigurations.client.config.home-manager.users.tom;
      cfgOf = h: self.nixosConfigurations.${h}.config;
      homeHosts = [
        "strix-coordinator"
        "strix-worker"
        "client"

        "nas"
      ];
    in
    assert strixHome.home.username == "tom";
    assert !strixHome.programs.atuin.enable;
    assert !(strixHome.systemd.user.services ? parakeet-service);
    assert !(strixHome.systemd.user.services ? speech-wake);
    assert !(strixHome.systemd.user.services ? voxtype);
    assert !(strixHome.xdg.configFile ? "pipewire/pipewire.conf.d/60-client-mic.conf");
    assert builtins.all (
      h:
      let
        hm = (cfgOf h).home-manager.users.tom;
      in
      !(hm.systemd.user.services ? herdr)
      && !(hm.systemd.user.services ? herdr-web-ui)
      && !(builtins.any (p: lib.getName p == "herdr") hm.home.packages)
      && !(hm.xdg.configFile ? "herdr/config.toml")
      && !(hm.xdg.configFile ? "herdr/desktop-client.toml")
      && !(hm.home.sessionVariables ? HERDR_PROJECTOR_TARGET)
      && !((cfgOf h).systemd.services ? herdr-web-ui-serve)
    ) homeHosts;
    assert !(inputs ? herdr);
    assert !(builtins.any (p: lib.getName p == "herdr-kitten") strixHome.home.packages);
    assert !(strixHome.xdg.configFile ? "kitty-herdr-nix.conf");
    assert lib.hasInfix ''"Meta+Return": exec("domicile-apps", "terminal")'' (
      builtins.readFile ../modules/domicile-session/stock.tsx
    );
    assert !(clientHome.xdg.configFile ? "domicile/imagine");
    assert builtins.all (f: !(lib.hasPrefix ".local/share/imagine-shell" f.target)) (
      builtins.attrValues clientHome.home.file
    );
    assert lib.hasInfix ''export const terminal = ["domicile-apps", "terminal"];'' (
      builtins.readFile ../modules/domicile-session/stock.tsx
    );
    assert
      !(builtins.any (
        l: lib.hasPrefix "map " l && (lib.hasInfix " hk " l || lib.hasPrefix "map ctrl+b " l)
      ) (lib.splitString "\n" (builtins.readFile ../home/dot_config/kitty/kitty.conf)));

    assert builtins.all (h: !((cfgOf h).systemd.user.services ? browser-desktop)) homeHosts;
    assert builtins.all
      (
        h:
        let
          names = p: p.pname or p.name or "";
          isChrome = p: lib.hasPrefix "google-chrome" (names p);
          homePkgs = (cfgOf h).home-manager.users.tom.home.packages;
        in
        !(builtins.any isChrome (cfgOf h).environment.systemPackages) && !(builtins.any isChrome homePkgs)
      )
      [
        "strix-coordinator"
        "strix-worker"
      ];

    assert !(strixHome.systemd.user.services ? wayvnc);
    assert builtins.all (
      h:
      let
        c = cfgOf h;
        hm = c.home-manager.users.tom;
      in
      c.myDisplay.enable == (h == "client")
      && c.services.greetd.enable == c.myDisplay.enable
      && c.xdg.portal.enable == c.myDisplay.enable
      && c.services.pipewire.enable == c.myDisplay.enable
      && c.services.pipewire.pulse.enable == c.myDisplay.enable
      && c.security.rtkit.enable == c.myDisplay.enable
      && c.services.gvfs.enable == c.myDisplay.enable
      && c.services.fprintd.enable == c.myDisplay.enable
      && c.hardware.bluetooth.enable == c.myDisplay.enable
      && c.programs.dconf.enable == c.myDisplay.enable
      && c.boot.plymouth.enable == c.myDisplay.enable
      && hm.gtk.enable == c.myDisplay.enable
      && c.services.gnome.gnome-keyring.enable == (c.systemd.services ? keyring-unlock-boot)
      && (c.services.pipewire.wireplumber.extraConfig ? "51-client-default-source") == c.myDisplay.enable
      && (c.programs.domicile.enable or false) == c.myDisplay.enable
      && !c.programs.sway.enable
      && !c.programs.niri.enable
      && !(c.programs ? swayPhysical)
      && !hm.programs.waybar.enable
      && !hm.services.mako.enable
      && !(hm.systemd.user.services ? mako)
      && !(hm.systemd.user.services ? vicinae)
      && !(hm.home.sessionVariables ? HERDR_SWAY_LOCAL)
      && builtins.all (name: !(hm.xdg.configFile ? ${name})) [
        "sway"
        "sway-local.conf"
        "niri"
        "kanshi"
        "mako/config"
        "vicinae/settings.json"
      ]
      && !(builtins.any (
        p:
        builtins.elem (lib.getName p) [
          "sway"
          "sway-unwrapped"
          "niri"
          "vicinae"
          "mako"
          "waybar"
          "kanshi"
          "swayidle"
          "swaybg"
          "wl-gammarelay-rs"
          "dmenu"
          "fuzzel"
          "rofi"
          "wofi"
        ]
      ) (hm.home.packages ++ c.environment.systemPackages))
      && (
        !c.myDisplay.enable
        || lib.hasInfix "/bin/domicile-physical-session" c.services.greetd.settings.initial_session.command
      )
    ) homeHosts;
    assert (cfgOf "client").myDisplay.enable;
    assert (cfgOf "client").systemd.services.greetd.restartIfChanged == false;
    assert
      let
        g = (cfgOf "client").services.greetd;
        svc = (cfgOf "client").systemd.services.greetd.serviceConfig;
        is = g.settings.initial_session;
        ds = g.settings.default_session;
        iw = lib.splitString " " is.command;
        dw = lib.splitString " " ds.command;
      in
      g.settings.general.runfile == "/run/greetd/${svc.RuntimeDirectory}.run"
      && svc.RuntimeDirectory == "greetd"
      && !(svc ? RuntimeDirectoryPreserve)
      && svc.Restart == "on-success"
      && is.user == "tom"
      && builtins.length iw == 4
      && lib.hasSuffix "/bin/domicile-greetd-guard" (builtins.elemAt iw 0)
      && lib.hasSuffix "/bin/domicile-physical-session" (builtins.elemAt iw 1)
      && lib.hasSuffix "/bin/bash" (builtins.elemAt iw 2)
      && builtins.elemAt iw 3 == "-l"
      && ds.user == "tom"
      &&
        dw == [
          (builtins.elemAt iw 0)
          "--handoff"
          (builtins.elemAt iw 2)
          "-l"
        ];
    assert (cfgOf "client").services.getty.autologinUser == "tom";
    assert builtins.all (ext: !(builtins.hasAttr "domicile/domicile.${ext}" clientHome.xdg.configFile))
      [
        "tsx"
        "ts"
        "js"
        "mjs"
        "json"
      ];
    assert
      let
        user = builtins.fromJSON (builtins.readFile ../home/dot_config/domicile/domicile.json);
      in
      user.terminal == [
        "domicile-apps"
        "terminal"
      ]
      &&
        user.input.keyboard.repeat == {
          delay_ms = 200;
          rate = 25;
        }
      && user.startup.commands == [ ]
      &&
        user.shell_options.imagine_apps.rescue == [
          "domicile-apps"
          "rescue"
        ];
    assert builtins.all
      (
        hm:
        hm.gtk.enable
        && lib.hasPrefix "MacTahoe-" hm.gtk.theme.name
        && lib.hasPrefix "MacTahoe" hm.gtk.iconTheme.name
        && builtins.all (f: hm.xdg.configFile ? "gtk-4.0/${f}") [
          "gtk.css"
          "gtk-dark.css"
          "assets"
        ]
        && hm.xdg.configFile ? "themes/noir/gtk-4.0"
        && lib.hasInfix "MacTahoe" (toString hm.xdg.configFile."themes/noir/gtk-4.0".source)
        && !(hm.xdg.configFile ? "themes/noir/gtk4.css")
      )
      [
        clientHome
      ];
    assert (cfgOf "client").myDisplay.enable;
    assert !(cfgOf "strix-coordinator").myDisplay.enable;
    assert builtins.all
      (
        h:
        let
          hm = self.nixosConfigurations.${h}.config.home-manager.users.tom;
        in
        (builtins.elem pkgs.llm-agents.claude-desktop hm.home.packages == (h == "client"))
        && !(builtins.elem pkgs.llm-agents.chatgpt hm.home.packages)
        && !(builtins.any (n: hm.xdg.desktopEntries ? ${n}) [
          "chatgpt"
          "claude"
          "gcloud"
          "github"
          "open-webui"
          "perplexity"
          "photos"
          "railway"
          "soundcloud"
          "whatsapp"
          "youtube-music"
        ])
      )
      [
        "client"
        "strix-coordinator"
      ];
    assert builtins.all
      (
        h:
        let
          cfg = self.nixosConfigurations.${h}.config;
          names = map lib.getName (
            builtins.filter lib.isDerivation (
              cfg.home-manager.users.tom.home.packages ++ cfg.environment.systemPackages
            )
          );
          forbidden = [
            "brave"
            "cmux"
          ]
          ++ lib.optional (h != "client") "claude-desktop";
        in
        !(builtins.any (n: builtins.any (p: lib.hasPrefix p n) forbidden) names)
      )
      [
        "client"
        "strix-coordinator"
        "strix-worker"
        "nas"
      ];

    assert builtins.all (
      host: builtins.elem pkgs.llm-agents.herdr-core host.config.home-manager.users.tom.home.packages
    ) (builtins.attrValues self.nixosConfigurations);

    assert !(cfgOf "nas").myDisplay.enable;
    assert clientHome.home.username == "tom";
    assert builtins.all (f: lib.hasPrefix "." f.target) (builtins.attrValues clientHome.home.file);
    assert clientHome.xdg.userDirs.enable;
    assert !clientHome.xdg.userDirs.createDirectories;
    assert clientHome.xdg.userDirs.package == null;
    assert clientHome.xdg.userDirs.download == "/home/tom/Downloads";
    assert clientHome.xdg.userDirs.pictures == "/home/tom/Pictures";
    assert clientHome.xdg.userDirs.videos == "/home/tom/Videos";
    assert builtins.all (lib.hasPrefix "/home/tom/.local/share/user-dirs/") (
      with clientHome.xdg.userDirs;
      [
        desktop
        documents
        music
        projects
        publicShare
        templates
      ]
    );
    assert
      !(builtins.any (a: lib.hasInfix "/home/tom/mecattaf" a.data) (
        builtins.attrValues clientHome.home.activation
      ));
    assert
      let
        client = cfgOf "client";
        inherit (client.myAirpods) pods dictation;
        has = name: builtins.any (p: lib.getName p == name) client.environment.systemPackages;
        tools = builtins.filter (p: lib.hasPrefix "voxtype" (lib.getName p)) clientHome.home.packages;
        cfg = dictation.settings;
      in
      has "pods" == pods.enable
      && has "airpods-doctor" == pods.enable
      && has "podpower" != pods.enable
      && (client.systemd.user.services ? podsd) == pods.enable
      && (
        pods.enable
        -> (
          client.systemd.user.services.podsd.wantedBy == [ "graphical-session.target" ]
          && !client.systemd.user.services.podsd.restartIfChanged
          && !client.services.pipewire.wireplumber.extraConfig."52-airpods"."wireplumber.settings"."bluetooth.autoswitch-to-headset-profile"
        )
      )
      && (clientHome.xdg.configFile ? "voxtype/config.toml") == dictation.enable
      && (map lib.getName tools == lib.optional dictation.enable "voxtype-openvino")
      && !(client.systemd.user.services ? voxtype)
      && !cfg.hotkey.enabled
      && cfg.engine == "openvino"
      && cfg.openvino.device == "NPU"
      && cfg.openvino.language != "auto"
      && cfg.audio.max_duration_secs < 30
      && cfg.output.mode == "file"
      && lib.hasPrefix "/run/user/" cfg.output.file_path
      && !cfg.output.fallback_to_clipboard;
    assert builtins.all (file: !(lib.hasInfix "voxtype" (builtins.readFile file))) [
      ../modules/domicile-session/stock.tsx
      ../modules/domicile-session/rescue.tsx
    ];
    assert !(clientHome.systemd.user.services ? voxtype);
    assert !(clientHome.systemd.user.services ? parakeet-service);
    assert !(clientHome.systemd.user.services ? speech-wake);
    assert !(builtins.any (p: lib.getName p == "dictate-hold") clientHome.home.packages);
    assert !(builtins.any (p: lib.getName p == "herdr-kitten") clientHome.home.packages);
    assert !(clientHome.systemd.user.services ? wayvnc);
    assert !(clientHome.xdg.configFile ? "wayvnc/config");
    assert !(clientHome.xdg.dataFile ? "remmina/strix.remmina");
    assert !(strixHome.xdg.dataFile ? "remmina/client.remmina");
    assert
      !builtins.elem 5900 (
        self.nixosConfigurations.client.config.networking.firewall.interfaces.tailscale0.allowedTCPPorts
          or [ ]
      );
    assert builtins.all
      (mapping: lib.hasInfix mapping (builtins.readFile ../modules/domicile-session/stock.tsx))
      [
        "ELAN9008:00 04F3:425B"
        "ELAN9009:00 04F3:425A"
        "drm-21536134253248512"
        "drm-21536134253248513"
        ''"disable_while_typing": "libinput"''
        ''"scroll_acceleration": false''
      ];

    assert
      !builtins.elem 5900 (
        self.nixosConfigurations.strix-coordinator.config.networking.firewall.interfaces.tailscale0.allowedTCPPorts
          or [ ]
      );

    pkgs.runCommand "home-profiles" { } ''
      touch "$out"
    '';

  raw-dotfiles-guard =
    let
      guard = pkgs.callPackage ../pkgs/raw-dotfiles-guard.nix { };
      homeOf = h: self.nixosConfigurations.${h}.config.home-manager.users.tom;
      entry = (homeOf "nas").home.activation.rawDotfilesGuard;
    in
    assert (homeOf "strix-coordinator").rawDotfiles.programs == [ ];
    assert (homeOf "client").rawDotfiles.programs == [ ];
    assert (homeOf "client").rawDotfiles.inStore;
    assert !((homeOf "client").home.activation ? rawDotfilesGuard);
    assert !(self.nixosConfigurations.client.config.systemd.services ? dotfiles-bootstrap);
    assert
      !(builtins.any (
        f: builtins.isAttrs f.source && lib.hasInfix "/mecattaf/" (f.source.buildCommand or "")
      ) (builtins.attrValues (homeOf "client").home.file));
    assert (homeOf "strix-coordinator").rawDotfiles.inStore;
    assert !((homeOf "strix-coordinator").home.activation ? rawDotfilesGuard);
    assert !(self.nixosConfigurations.strix-coordinator.config.systemd.services ? dotfiles-bootstrap);
    assert
      !(builtins.any (
        f: builtins.isAttrs f.source && lib.hasInfix "/mecattaf/" (f.source.buildCommand or "")
      ) (builtins.attrValues (homeOf "strix-coordinator").home.file));
    assert !(homeOf "nas").rawDotfiles.inStore;
    assert
      entry.before == [
        "checkLinkTargets"
        "writeBoundary"
      ];
    assert lib.hasInfix "/bin/raw-dotfiles-guard" entry.data;
    pkgs.runCommand "raw-dotfiles-guard" { } ''
      set +e -u
      progs="journal-day seats hc-station runtime-test"
      mk() {
        mkdir -p "$1/.git" "$1/home/dot_local/bin"
        for p in $progs; do
          printf '#!/bin/sh\n' > "$1/home/dot_local/bin/$p"
          chmod +x "$1/home/dot_local/bin/$p"
        done
      }

      mk "$TMPDIR/complete"
      res=$(${lib.getExe guard} "$TMPDIR/complete" $progs 2>&1)
      rc=$?
      echo "$res"
      [ "$rc" -eq 0 ] || { echo "complete fixture: rc=$rc" >&2; exit 1; }
      case "$res" in *"ok (4 programs)"*) ;; *) echo "complete fixture: no ok line" >&2; exit 1 ;; esac

      mk "$TMPDIR/stale"
      rm "$TMPDIR/stale/home/dot_local/bin/journal-day"
      res=$(${lib.getExe guard} "$TMPDIR/stale" $progs 2>&1)
      rc=$?
      echo "$res"
      [ "$rc" -ne 0 ] || { echo "stale fixture: guard passed" >&2; exit 1; }
      case "$res" in *"bin/journal-day does not exist"*) ;; *) echo "stale fixture: journal-day not named" >&2; exit 1 ;; esac
      case "$res" in *"bin/hc-station does not exist"*) echo "stale fixture: named a present program" >&2; exit 1 ;; esac

      res=$(${lib.getExe guard} "$TMPDIR/absent" $progs 2>&1)
      rc=$?
      echo "$res"
      [ "$rc" -eq 0 ] || { echo "absent checkout: rc=$rc" >&2; exit 1; }
      case "$res" in *warning*) ;; *) echo "absent checkout: no warning" >&2; exit 1 ;; esac

      touch "$out"
    '';

  hm-session-vars =
    pkgs.runCommand "hm-session-vars"
      {
        nativeBuildInputs = [
          pkgs.bashInteractive
          pkgs.fish
          pkgs.coreutils
          pkgs.gnused
          pkgs.gnugrep
        ];
        BASH_PROFILE = ../home/dot_bash_profile;
        FISH_READER = ../home/dot_config/fish/conf.d/hm-session-vars.fish;
      }
      ''
        bash ${../tests/hm-session-vars/test.sh}
        touch "$out"
      '';
}
