{
  lib,
  gufo,
  nemo-speech-cpp,
  aotriton,
  extensionRevision,
}:
let
  corePatch = ../tools/diarization-bench/gufo-segments.patch;
  corePatchSha256 = builtins.hashFile "sha256" corePatch;
  noNpuPatch = ../tools/diarization-bench/gufo-no-npu.patch;
  noNpuPatchSha256 = builtins.hashFile "sha256" noNpuPatch;
  extension = {
    outPath = ./gufo-extensions/call-diarization;
    rev = extensionRevision;
  };
  manifest = builtins.fromJSON (builtins.readFile (extension.outPath + "/extension.json"));
  providers = manifest.providers or [ ];
  providerIds = map (provider: provider.id) providers;
  # v0.41's Nix metadata helper represents lock/discovery selection only. Read
  # this exact explicit manifest instead of advertising uncompiled providers.
  extensionMetadata = {
    inherit providers;
    # Native model-sync profiles are distinct from supported provider model_ids.
    models = map (model: {
      inherit (model) id;
      extension = manifest.name;
    }) (manifest.models or [ ]);
    options = map (option: option // { providers = option.providers or providerIds; }) (
      manifest.options or [ ]
    );
    extensions = [ manifest.name ];
    selectionMode = "explicit";
  };
  discoveryCheck = ''grep -Fx "Extension selection: discovery"'';
  explicitCheck = ''grep -Fx "Extension selection: explicit"'';
  staleLicenseCheck = "test -f $out/share/licenses/gufo/third-party/LICENSE.ds4";
  installedLicenseCheck = "test -f $out/share/licenses/gufo/third-party/DS4-GB10.txt";
  base = gufo.override {
    checked = true;
    extensionsFromLock = false;
    extensions = [ extension ];
    # This package uses the native SDK's Vulkan implementation. The NPU is
    # permanently retired; do not inherit Gufo's default XRT/IRON scope.
    xrt = null;
    iron = null;
    revision = "${gufo.revision}-call-diarization-${builtins.substring 0 12 corePatchSha256}-nonpu-${
      builtins.substring 0 12 noNpuPatchSha256
    }";
  };
in
base.overrideAttrs (old: {
  pname = "gufo-call-diarization";
  patches = (old.patches or [ ]) ++ [
    corePatch
    noNpuPatch
  ];
  buildInputs = (old.buildInputs or [ ]) ++ [ nemo-speech-cpp aotriton ];
  cmakeFlags = (old.cmakeFlags or [ ]) ++ [
    "-DGUFO_EXTENSIONS=call_diarization"
    "-DENGINE_ENABLE_HIP=ON"
    "-DENGINE_ENABLE_NPU=OFF"
  ];

  doCheck = true;
  checkPhase = ''
    runHook preCheck
    cmake --build . --parallel "$NIX_BUILD_CORES" --target \
      nemotron_transcribe_runner_test vibevoice_contract_test vibevoice_model_files_test vibevoice_tokenizer_test vibevoice_streaming_test vibevoice_dflash_test vibevoice_attention_modes_test vibevoice_dflash_runtime_test vibevoice_component_trace vibevoice_streaming_trace transcribe_cli_test audio_asr_result_test audio_buffer_test
    ctest --output-on-failure -R '^(nemotron_transcribe[.]runner|call_diarization[.]vibevoice_(contract|model_files|tokenizer|streaming|dflash)|transcribe_cli_test|audio_asr_result_test|audio_buffer_test)$'
    runHook postCheck
  '';
  # Keep the upstream installed binary, license, help and extension checks;
  # adjust its two-state selection expectation and stale DS4 license filename.
  installCheckPhase =
    assert lib.assertMsg (
      builtins.length (lib.splitString discoveryCheck old.installCheckPhase) == 2
    ) "gufo-call-diarization: upstream selection install check changed; inspect it before overriding";
    assert lib.assertMsg (
      builtins.length (lib.splitString staleLicenseCheck old.installCheckPhase) == 2
    ) "gufo-call-diarization: upstream license install check changed; inspect it before overriding";
    builtins.replaceStrings [ discoveryCheck staleLicenseCheck ] [ explicitCheck installedLicenseCheck ]
      old.installCheckPhase;

  passthru = (old.passthru or { }) // {
    inherit
      corePatchSha256
      noNpuPatchSha256
      extensionRevision
      extensionMetadata
      ;
    nativeSpeechSdk = nemo-speech-cpp;
    speechBackend = "vulkan";
  };
  meta = old.meta // {
    description = "Gufo call diarization bundle with timed speaker results";
  };
})
