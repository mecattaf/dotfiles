{
  lib,
  stdenv,
  fetchurl,
  unzip,
  autoPatchelfHook,
}:
# AMD Loom: the compiler, runtime and model server of ROCm HRX
# (github.com/ROCm/hrx-system). This is the native half of the hrx-loom 0.3.0
# release wheel, the artifact AMD publishes for Linux: PyPI and the v0.3.0
# GitHub release carry the same bytes, and the Granite Vision Loom card pins
# this sha256 in its llm_config.json. No ROCm is involved: libamdf (inside
# libiree.so) drives the GPU through the kernel's amdgpu/KFD driver
# (/dev/kfd, /dev/dri), and libloomc.so compiles the card's .loom programs at
# load time.
#
# Only the native tools are installed. The Python SDK, including loom-fetch,
# is left out: model bytes reach the Strix only as a NAS Library loan
# (lib/vision-models.json), never as a fetch from the Hub.
stdenv.mkDerivation (finalAttrs: {
  pname = "hrx-loom";
  version = "0.3.0";

  src = fetchurl {
    url = "https://files.pythonhosted.org/packages/9b/c1/86a4c6bb87d11966dc53990c1063c4dde1e7f3c5cf3efb9e03d5c75c3cc5/hrx_loom-${finalAttrs.version}-py3-none-manylinux_2_39_x86_64.whl";
    hash = "sha256-YlK7DfJiNRF1vbLEqsoi/6Y9gNeRZZqk0vpckqCvQm8=";
  };

  nativeBuildInputs = [
    unzip
    autoPatchelfHook
  ];
  # libloomc.so needs libstdc++ (GLIBCXX_3.4.31) and libgcc_s; the rest needs
  # only glibc (2.39 or newer).
  buildInputs = [ stdenv.cc.cc.lib ];

  unpackPhase = ''
    runHook preUnpack
    unzip -q "$src"
    runHook postUnpack
  '';

  dontConfigure = true;
  dontBuild = true;
  # Keep the vendor binaries byte-for-byte apart from their ELF interpreter
  # and RUNPATH.
  dontStrip = true;

  # The wheel installs its tools and their two libraries side by side
  # (RUNPATH $ORIGIN); keep that directory and link the tools into bin.
  installPhase = ''
    runHook preInstall
    scripts=hrx_loom-${finalAttrs.version}.data/scripts
    install -Dm755 -t "$out/lib/hrx-loom" "$scripts"/*
    mkdir -p "$out/bin"
    for tool in "$scripts"/*; do
      name="$(basename "$tool")"
      case "$name" in
        *.so) ;;
        *) ln -s "../lib/hrx-loom/$name" "$out/bin/$name" ;;
      esac
    done
    install -Dm644 -t "$out/share/licenses/hrx-loom" \
      hrx_loom-${finalAttrs.version}.dist-info/licenses/LICENSE
    runHook postInstall
  '';

  # Proves the patched binaries load and run. Neither command opens a device.
  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    "$out/bin/loom-serve" --version
    "$out/bin/loom-serve" --help >/dev/null
    runHook postInstallCheck
  '';

  meta = {
    description = "AMD Loom (ROCm HRX) compiler, runtime and model server";
    homepage = "https://github.com/ROCm/hrx-system";
    license = with lib.licenses; [
      asl20
      llvm-exception
    ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
    platforms = [ "x86_64-linux" ];
    mainProgram = "loom-serve";
  };
})
