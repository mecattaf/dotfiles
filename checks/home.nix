{
  pkgs,
  self,
  lib,
}:
{
  home-profiles =
    let
      configs = lib.mapAttrs (_: host: host.config) self.nixosConfigurations;
      homeOf = host: configs.${host}.home-manager.users.tom;
      clientHome = homeOf "client";
      greetd = configs.client.systemd.services.greetd;
      dictation = configs.client.myAirpods.dictation.settings;
    in
    # Only the seat runs a desktop. The NAS and the compute hosts are headless.
    assert lib.all (
      cfg:
      cfg.myDisplay.enable == cfg.myFleet.has "seat"
      && cfg.services.greetd.enable == cfg.myDisplay.enable
      && cfg.services.pipewire.enable == cfg.myDisplay.enable
    ) (lib.attrValues configs);

    # A switch must not end the desktop. #734: every greetd start is a fresh
    # user-class session, so its run file lives in the runtime directory that
    # systemd removes with the service.
    assert !greetd.restartIfChanged;
    assert
      configs.client.services.greetd.settings.general.runfile
      == "/run/greetd/${greetd.serviceConfig.RuntimeDirectory}.run";
    assert !(greetd.serviceConfig ? RuntimeDirectoryPreserve);
    # A managed config beside Domicile's own domicile.json prevents the next
    # login, and a store link in its place prevents saving.
    assert lib.all (ext: !(clientHome.xdg.configFile ? "domicile/domicile.${ext}")) [
      "tsx"
      "ts"
      "js"
      "mjs"
      "json"
    ];

    # A host without a checkout has no home file and no activation that needs
    # one. The NAS edits its raw dotfiles in the checkout.
    assert lib.all
      (
        host:
        let
          home = homeOf host;
        in
        home.rawDotfiles.inStore
        && !(lib.any (
          file: lib.isAttrs file.source && lib.hasInfix "/mecattaf/" (file.source.buildCommand or "")
        ) (lib.attrValues home.home.file))
        && !(lib.any (step: lib.hasInfix "/home/tom/mecattaf" step.data) (
          lib.attrValues home.home.activation
        ))
      )
      [
        "client"
        "strix-coordinator"
      ];
    assert !(homeOf "nas").rawDotfiles.inStore;
    # Home Manager places hidden files only in the client's home.
    assert lib.all (file: lib.hasPrefix "." file.target) (lib.attrValues clientHome.home.file);

    # Voxtype on the NPU: OpenVINO 2026.4 returns empty text past 30 s and fails
    # on automatic language detection. Dictation starts by hand and writes a file.
    assert dictation.audio.max_duration_secs < 30 && dictation.openvino.language != "auto";
    assert !dictation.hotkey.enabled && !(configs.client.systemd.user.services ? voxtype);
    assert dictation.output.mode == "file" && !dictation.output.fallback_to_clipboard;
    assert lib.hasPrefix "/run/user/" dictation.output.file_path;
    pkgs.runCommand "home-profiles" { } ''touch "$out"'';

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
