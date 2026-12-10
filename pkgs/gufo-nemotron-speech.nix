{
  gufo,
  nemo-speech-cpp,
  extensionRevision,
}:
let
  corePatch = ../tools/diarization-bench/gufo-segments.patch;
  corePatchSha256 = builtins.hashFile "sha256" corePatch;
  extension = {
    outPath = ./gufo-extensions/nemotron-transcribe;
    rev = extensionRevision;
  };
  base = gufo.override {
    checked = true;
    extensionsFromLock = false;
    extensions = [ extension ];
    # This package uses the native SDK's Vulkan implementation. The NPU is
    # permanently retired; do not inherit Gufo's default XRT/IRON scope.
    xrt = null;
    iron = null;
    revision = "${gufo.revision}-nemotron-${builtins.substring 0 12 corePatchSha256}";
  };
in
base.overrideAttrs (old: {
  pname = "gufo-nemotron-speech";
  patches = (old.patches or [ ]) ++ [ corePatch ];
  buildInputs = (old.buildInputs or [ ]) ++ [ nemo-speech-cpp ];
  cmakeFlags = (old.cmakeFlags or [ ]) ++ [ "-DENGINE_ENABLE_HIP=OFF" ];

  doCheck = true;
  checkPhase = ''
    runHook preCheck
    cmake --build . --parallel "$NIX_BUILD_CORES" --target \
      nemotron_transcribe_runner_test transcribe_cli_test audio_asr_result_test audio_buffer_test
    ctest --output-on-failure -R '^(nemotron_transcribe[.]runner|transcribe_cli_test|audio_asr_result_test|audio_buffer_test)$'
    runHook postCheck
  '';

  passthru = (old.passthru or { }) // {
    inherit corePatchSha256 extensionRevision;
    nativeSpeechSdk = nemo-speech-cpp;
    speechBackend = "vulkan";
  };
  meta = old.meta // {
    description = "Gufo with native NVIDIA Nemotron Transcribe SDK integration and timed speaker results";
  };
})
