{ config, inputs, lib, pkgs, ... }:
{
  imports = [ inputs.voxtype.homeManagerModules.default ];

  # Imagine leases one native controller process from Domicile. Its
  # GTK/native/Quickshell frontends stay off; capture ends with the desktop.
  programs.voxtype = {
    enable = true;
    package = inputs.voxtype.packages.${pkgs.stdenv.hostPlatform.system}.default;
    model.name = null;
    service.enable = false;
    settings = {
      state_file = "auto";
      hotkey.enabled = false;
      osd.enabled = false;
      tray.enabled = false;
      whisper = {
        mode = "remote";
        remote_endpoint = "http://strix-coordinator:8731";
        remote_model = "qwen3-asr-1.7b";
        remote_timeout_secs = 120;
        language = "auto";
        translate = false;
        streaming = false;
      };
      audio = {
        device = "default";
        sample_rate = 16000;
        max_duration_secs = 120;
        external_trigger_silence_timeout_secs = 0;
        keep_failed_recordings = true;
        feedback.enabled = false;
      };
      output = {
        mode = "file";
        file_path = "${config.xdg.stateHome}/voxtype/last-transcript.txt";
        auto_submit = false;
        fallback_to_clipboard = false;
        notification = {
          on_recording_start = false;
          on_recording_stop = false;
          on_transcription = false;
          on_no_speech = false;
          show_edits = false;
        };
      };
    };
  };
}
