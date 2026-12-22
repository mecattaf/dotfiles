{ pkgs, self }:
{
  qwen-speech =
    pkgs.runCommand "qwen-speech-tests"
      {
        nativeBuildInputs = [ pkgs.python3 ];
      }
      ''
        mkdir -p repo/pkgs repo/tests/qwen-speech
        cp -r ${../pkgs/qwen-speech} repo/pkgs/qwen-speech
        cp ${../tests/qwen-speech/test_speech.py} repo/tests/qwen-speech/test_speech.py
        python3 repo/tests/qwen-speech/test_speech.py
        touch "$out"
      '';

  qwen-speech-topology =
    let
      coord = self.nixosConfigurations.strix-coordinator.config;
      speechUnit = coord.systemd.user.services.qwen-tts;
    in
    assert speechUnit.wantedBy == [ ];
    assert speechUnit.serviceConfig.Type == "notify";
    assert
      speechUnit.environment.VK_ICD_FILENAMES
      == "/run/opengl-driver/share/vulkan/icd.d/radeon_icd.x86_64.json";

    assert builtins.elem pkgs.qwen-speech
      self.nixosConfigurations.client.config.home-manager.users.tom.home.packages;
    assert
      !(builtins.elem pkgs.qwentts self.nixosConfigurations.client.config.home-manager.users.tom.home.packages);
    pkgs.runCommand "qwen-speech-topology" { } ''touch "$out"'';

  call-diarize-start =
    pkgs.runCommand "call-diarize-start"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.bash
          pkgs.coreutils
        ];
      }
      ''
        set -euo pipefail

        export HOME="$TMPDIR/home"
        export PYTHONDONTWRITEBYTECODE=1
        export LOCAL_MODEL_ENDPOINT=${(import ../lib/local-model.nix).endpoint}
        export CALL_DIARIZE_START_SCRIPT=${../home/dot_local/bin/call-diarize-start}
        export CALL_RECORD_SCRIPT=${../home/dot_local/bin/call-record}
        mkdir -p "$HOME"

        python3 -m unittest discover \
          -s ${../tests/call-diarize-start} \
          -p 'test_*.py' \
          -v

        touch "$out"
      '';

  utility-storage =
    let
      owner = self.nixosConfigurations.nas.config.home-manager.users.tom;
      compute = self.nixosConfigurations.strix-coordinator.config;
    in
    assert owner.systemd.user.paths ? speech-queue;
    assert owner.systemd.user.services ? speech-queue;
    assert owner.systemd.user.timers.speech-queue.Timer.OnCalendar == "*-*-* 06:05:00";
    assert !(compute.systemd.user.services ? speech-queue);
    assert !(compute.systemd.user.paths ? speech-queue);
    assert !(compute.systemd.user.timers ? speech-queue);
    assert !(compute.home-manager.users.tom.systemd.user.services ? speech-queue);
    pkgs.runCommand "utility-storage"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.systemd
          pkgs.utility-storage
        ];
      }
      ''
        export PYTHONDONTWRITEBYTECODE=1
        export PYTHONPATH=${../lib/python}
        export CALL_DIARIZE_REMOTE_SCRIPT=${../home/dot_local/bin/call-diarize-remote}
        export RECORDING_STAGE_SCRIPT=${../home/dot_local/bin/recording-transcript-stage}
        export RECORDING_STAGE_BIN=${pkgs.utility-storage}/bin/recording-transcript-stage
        export SPEECH_QUEUE_SCRIPT=${../pkgs/speech-session/queue.py}
        python3 -m unittest discover -s ${../tests/utility-storage} -v
        python3 -m unittest discover -s ${../tests/speech-session} -v
        touch "$out"
      '';
}
