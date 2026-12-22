{
  lib,
  rustPlatform,
  voxtype,
  openvino-genai,
  openvino-tokenizers,
}:
# nixpkgs' Voxtype with its OpenVINO Whisper engine compiled in, so Whisper can
# run on the Intel NPU. Three things the stock package lacks:
#   * the cargo feature. buildRustPackage turns buildFeatures into
#     cargoBuildFeatures before overrideAttrs runs, so the cargo* names are
#     set here; overriding buildFeatures changes nothing;
#   * openvino-genai 0.11.2. nixpkgs resolves the crate to 0.11.0, which has no
#     WhisperPipeline::with_properties. The patch moves the four openvino-rs
#     lock entries to crates.io 0.11.2 and drops upstream's git fork;
#   * the two library paths. nixpkgs keeps libopenvino_tokenizers.so apart
#     from libopenvino_genai_c.so, and GenAI's C API then fails every pipeline
#     creation with status -17.
assert lib.assertMsg (voxtype.version == "1.1.1")
  "pkgs/voxtype-openvino: the lock patch is for Voxtype 1.1.1; nixpkgs now has ${voxtype.version}. Check whether the override is still needed.";
voxtype.overrideAttrs (
  finalAttrs: old: {
    pname = "voxtype-openvino";

    cargoBuildFeatures = old.cargoBuildFeatures ++ [ "openvino-whisper" ];
    cargoCheckFeatures = old.cargoCheckFeatures ++ [ "openvino-whisper" ];

    # Replaces nixpkgs' openvino-genai-from-crates-io.patch (0.11.0).
    patches = [ ./openvino-genai-0.11.2.patch ];
    cargoDeps = rustPlatform.fetchCargoVendor {
      inherit (finalAttrs) pname version src;
      patches = [ ./openvino-genai-0.11.2.patch ];
      hash = "sha256-3Na4UaYQQxFj/pjks9eCyj0VFFa1cY59CjbuHwaj4vw=";
    };

    # Defaults only: VOXTYPE_OPENVINO_DIR overrides [openvino] openvino_dir.
    postInstall = old.postInstall + ''
      wrapProgram $out/bin/voxtype \
        --set-default VOXTYPE_OPENVINO_DIR ${lib.getLib openvino-genai}/lib \
        --set-default OPENVINO_TOKENIZERS_PATH_GENAI ${lib.getLib openvino-tokenizers}/lib/libopenvino_tokenizers.so
    '';

    # Fail the build, not the first dictation, if nixpkgs moves a library or
    # the feature is left out again.
    postInstallCheck = (old.postInstallCheck or "") + ''
      test -e ${lib.getLib openvino-genai}/lib/libopenvino_genai_c.so
      test -e ${lib.getLib openvino-tokenizers}/lib/libopenvino_tokenizers.so
      HOME=$TMPDIR $out/bin/voxtype setup npu --status | grep -F "openvino-whisper feature compiled in"
    '';

    meta = old.meta // {
      description = "Voxtype with the OpenVINO Whisper engine (Intel NPU, GPU or CPU)";
    };
  }
)
