{
  lib,
  stdenv,
  fetchFromGitHub,
  cmake,
  ninja,
  pkg-config,
  shaderc,
  vulkan-loader,
  vulkan-headers,
  spirv-headers,
  sentencepiece,
  python3,
  sdkPatch ? ../../tools/diarization-bench/nvidia_sdk_details.patch,
}:

let
  sourceRevision = "abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8";
  llamaSource = fetchFromGitHub {
    owner = "ggml-org";
    repo = "llama.cpp";
    rev = "bd4f514db14d87fded667787a7a963bfbaa98e89";
    hash = "sha256-iYK2+ukOODgTMSO9shS4l5dSJ1jnVYy78W+EDdUq+Nk=";
  };
in
stdenv.mkDerivation {
  pname = "nemo-speech-cpp";
  version = "0.3.1-gufo-sdk3";

  src = fetchFromGitHub {
    owner = "NVIDIA";
    repo = "NeMo-Speech.cpp";
    rev = sourceRevision;
    hash = "sha256-gc+C76KLET15yFeoIX16tN3KZXkCGfMdiRb8HdkB8PM=";
  };

  # Append-only C SDK additions expose existing native result evidence and
  # cancellation to Gufo. Models and speculative CUDA kernels are not bundled.
  patches = lib.optional (sdkPatch != null) sdkPatch;

  nativeBuildInputs = [
    cmake
    ninja
    pkg-config
    shaderc
    python3
  ];
  buildInputs = [
    vulkan-loader
    vulkan-headers
    spirv-headers
    sentencepiece
  ];

  # GitHub's source archive leaves the pinned git submodule empty. Both source
  # inputs are fixed-output Nix dependencies; CMake fetches nothing at build time.
  preConfigure = ''
    mkdir -p llama.cpp
    cp -R ${llamaSource}/. llama.cpp/
    chmod -R u+w llama.cpp
  '';

  cmakeFlags = [
    "-DCMAKE_INSTALL_LIBDIR=lib"
    "-DNEMO_SPEECH_BUILD_ASR=ON"
    "-DNEMO_SPEECH_BUILD_DIAR=ON"
    "-DNEMO_SPEECH_BUILD_SPEECHLM=ON"
    "-DNEMO_SPEECH_BUILD_CLI=ON"
    "-DNEMO_SPEECH_BUILD_MIC_CAPTURE=OFF"
    "-DNEMO_SPEECH_BUILD_TTS=OFF"
    "-DNEMO_SPEECH_BUILD_NMT=OFF"
    "-DNEMO_SPEECH_BUILD_HTTP=OFF"
    "-DNEMO_SPEECH_BUILD_GRPC=OFF"
    "-DNEMO_SPEECH_BUILD_TESTS=OFF"
    "-DNEMO_SPEECH_BUILD_EXAMPLES=OFF"
    "-DNEMO_SPEECH_BUILD_TOOLS=OFF"
    "-DNEMO_SPEECH_GGML_PATCHED=OFF"
    "-DGGML_CUDA=OFF"
    "-DGGML_VULKAN=ON"
    "-DGGML_NATIVE=OFF"
    "-DGGML_CCACHE=OFF"
    "-DLLAMA_CURL=OFF"
  ];
  enableParallelBuilding = true;

  postInstall = ''
    test -f "$out/include/nemo_speech/asr.h"
    test -e "$out/lib/libnemo_speech_asr_c.so.3"
    grep -Fx '#define NEMO_SPEECH_ASR_SDK_ABI_VERSION 3' "$out/include/nemo_speech/asr.h"
  '';

  passthru = {
    inherit sourceRevision llamaSource;
    backend = "vulkan";
  };

  meta = {
    description = "Native NVIDIA speech SDK with Vulkan and Gufo result/cancellation extensions";
    homepage = "https://github.com/NVIDIA/NeMo-Speech.cpp";
    license = lib.licenses.asl20;
    platforms = [ "x86_64-linux" ];
    mainProgram = "nemo-speech";
  };
}
