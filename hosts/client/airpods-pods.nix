{
  config,
  lib,
  pkgs,
  ...
}:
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
      enable = lib.mkEnableOption "manual OpenVINO dictation with Voxtype";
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
      # Keep playback on A2DP while pods provides the microphone.
      services.pipewire.wireplumber.extraConfig."52-airpods" = {
        "wireplumber.settings"."bluetooth.autoswitch-to-headset-profile" = false;
      };

      environment.systemPackages = [
        pods
        doctor
      ];

      # Restarting podsd during a take can disconnect the buds (upstream #127).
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
