{
  config,
  lib,
  pkgs,
  ...
}:
# AirPods on the seat through pods (docs/client-airpods.md). No address is
# configured: pods takes any paired and bonded AirPods.
#
# One process may hold the AirPods control link (L2CAP PSM 0x1001). Here it is
# podsd: battery, listening modes, ear detection and a microphone that leaves
# playback on A2DP. podpower opens the same link, so ./airpods.nix installs it
# only while myAirpods.pods.enable is false.
let
  cfg = config.myAirpods;
  pods = pkgs.callPackage ../../pkgs/pods { };
  doctor = pkgs.callPackage ../../pkgs/airpods-doctor { inherit pods; };
  voxtype = pkgs.callPackage ../../pkgs/voxtype-openvino { };
  toml = pkgs.formats.toml { };
in
{
  options.myAirpods = {
    pods.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Run podsd as the owner of the AirPods control link. false restores podpower and the automatic call profile (./airpods.nix).";
    };
    dictation = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Install Voxtype with its OpenVINO engine and the config below. Nothing starts it and no key is bound. Off until asked for: turn it on once the NPU is enabled, or Voxtype falls back to GPU or CPU and only its log says so.";
      };
      settings = lib.mkOption {
        inherit (toml) type;
        description = "Voxtype's config.toml. checks.home-profiles holds the opt-in limits.";
      };
    };
  };

  config = lib.mkMerge [
    {
      assertions = [
        {
          assertion = cfg.dictation.enable -> cfg.pods.enable;
          message = "myAirpods.dictation.enable needs myAirpods.pods.enable: Voxtype records the default source, and without pods that is the AirPods call microphone, which turns playback to mono.";
        }
      ];

      myAirpods.dictation.settings = {
        engine = "openvino";
        state_file = "auto";
        hotkey.enabled = false; # no key is bound here; evdev hotkeys stay off
        osd.enabled = false;
        audio = {
          # The PipeWire default source. pods makes its own source
          # (pods_input.<model>, 64 kHz) the default on every link, and the
          # camera microphone takes over when the AirPods are away.
          device = "default";
          sample_rate = 16000;
          # Whisper on the NPU returns empty text past 30 s on OpenVINO 2026.4.
          max_duration_secs = 29;
          feedback.enabled = false;
        };
        vad = {
          enabled = true;
          backend = "energy";
        };
        openvino = {
          model = "base.en-int8";
          device = "NPU";
          # Pinned: automatic detection fails on the NPU path of 2026.4.
          language = "en";
          translate = false;
          on_demand_loading = false;
          streaming = false;
        };
        output = {
          # A file in the runtime directory: nothing is typed, nothing reaches
          # the clipboard (which is replicated to the NAS) or the disk.
          mode = "file";
          file_path = "/run/user/${toString config.myKeyringAutounlock.uid}/voxtype/last-transcript.txt";
          auto_submit = false;
          fallback_to_clipboard = false;
          notification = {
            on_recording_start = false;
            on_recording_stop = false;
            on_transcription = false;
          };
        };
      };
    }

    (lib.mkIf cfg.pods.enable {
      # No recorder may move the AirPods to the call profile (HFP): playback
      # would drop to 16 or 24 kHz mono for as long as it records. A start-up
      # setting; it takes effect when WirePlumber next starts. bluez5.codecs
      # stays unset: a list there also removes the call codecs.
      services.pipewire.wireplumber.extraConfig."52-airpods" = {
        "wireplumber.settings"."bluetooth.autoswitch-to-headset-profile" = false;
      };

      environment.systemPackages = [
        pods
        doctor
      ];

      # Upstream's unit and hardening, as shipped. ExecStart holds the pods
      # store path, so most nixpkgs bumps change the unit, and a switch
      # restarts a changed user unit of a running user manager. A restart
      # during a take can lose the AirPods (superultrainc/pods#127), hence
      # restartIfChanged: a new build runs from the next login or
      # `systemctl --user restart podsd`. A switch that removes the unit (the
      # rollback) still stops it.
      systemd.packages = [ pods ];
      systemd.user.services.podsd = {
        wantedBy = [ "graphical-session.target" ];
        restartIfChanged = false;
      };
    })

    (lib.mkIf cfg.dictation.enable {
      home-manager.users.tom = {
        home.packages = [ voxtype ];
        xdg.configFile."voxtype/config.toml".source =
          toml.generate "voxtype-config.toml" cfg.dictation.settings;
      };
    })
  ];
}
