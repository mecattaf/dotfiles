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
    # Upstream's package config prefixes this value with PACKAGE_PREFIX_DIR.
    # Keep it relative rather than accepting the Nix CMake hook's absolute path.
    "-DCMAKE_INSTALL_INCLUDEDIR=include"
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

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    mkdir -p "$TMPDIR/nemo-sdk-consumer"
    cat > "$TMPDIR/nemo-sdk-consumer/CMakeLists.txt" <<'EOF'
    cmake_minimum_required(VERSION 3.20)
    project(NeMoSdkConsumer LANGUAGES CXX)
    find_package(NeMoSpeech 0.3.1 EXACT CONFIG REQUIRED COMPONENTS ASR)
    add_executable(sdk_consumer sdk_consumer.cpp)
    target_link_libraries(sdk_consumer PRIVATE NeMoSpeech::ASR)
    add_executable(sdk_diar_contract "''${NEMO_GUARD_TEST_SOURCE_DIR}/tests/cpp/speechlm/test_sdk_diar_contract.cpp")
    target_link_libraries(sdk_diar_contract PRIVATE NeMoSpeech::ASR)
    add_executable(sdk_gpu_guard "''${NEMO_GUARD_TEST_SOURCE_DIR}/tests/cpp/speechlm/test_salm_gpu_guard.cpp")
    target_include_directories(sdk_gpu_guard PRIVATE
      "''${NEMO_GUARD_TEST_SOURCE_DIR}/src/speechlm"
      "''${NEMO_GUARD_TEST_SOURCE_DIR}/llama.cpp/ggml/include")
    find_library(GGML_CPU_LIBRARY NAMES ggml-cpu PATHS "''${NEMO_SDK_LIBDIR}" NO_DEFAULT_PATH REQUIRED)
    find_library(GGML_BASE_LIBRARY NAMES ggml-base PATHS "''${NEMO_SDK_LIBDIR}" NO_DEFAULT_PATH REQUIRED)
    target_link_libraries(sdk_gpu_guard PRIVATE "''${GGML_CPU_LIBRARY}" "''${GGML_BASE_LIBRARY}")
    EOF
    cat > "$TMPDIR/nemo-sdk-consumer/sdk_consumer.cpp" <<'EOF'
    #include <nemo_speech/asr.h>
    static_assert(NEMO_SPEECH_ASR_SDK_ABI_VERSION == 3);
    int main() { return nemo_speech_asr_sdk_abi_version() != 3; }
    EOF
    cmake -S "$TMPDIR/nemo-sdk-consumer" -B "$TMPDIR/nemo-sdk-consumer/build" \
      -DNeMoSpeech_DIR="$out/lib/cmake/NeMoSpeech" \
      -DNEMO_GUARD_TEST_SOURCE_DIR="$NIX_BUILD_TOP/$sourceRoot" \
      -DNEMO_SDK_LIBDIR="$out/lib"
    # Compile/link the public consumer without loading a model or probing a GPU.
    cmake --build "$TMPDIR/nemo-sdk-consumer/build" --parallel 1
    # This executable links only GGML CPU/base, never loads a model, and verifies
    # the pinned native abort behavior before checking quarantine boundaries.
    "$TMPDIR/nemo-sdk-consumer/build/sdk_gpu_guard"
    "$TMPDIR/nemo-sdk-consumer/build/sdk_diar_contract"
    runHook postInstallCheck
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
