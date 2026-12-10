{ lib, stdenv, stdenvNoCC, fetchFromGitHub, callPackage, cmake, ninja,
  pkg-config, python313, xz, hipRuntime, deviceLibs }:

let
  llvm = callPackage ./aotriton-llvm.nix {};
  triton = callPackage ./aotriton-triton.nix { inherit llvm deviceLibs; };
  pythonPackages = ps: with ps; [
    pip setuptools wheel packaging pyyaml numpy filelock iniconfig pluggy
    pybind11 pandas
  ];
  codegenPython = python313.withPackages pythonPackages;
  imagePython = python313.withPackages (ps: (pythonPackages ps) ++ [ triton ]);
  shimSource = fetchFromGitHub {
    owner = "ROCm";
    repo = "aotriton";
    rev = "7a6963a7265d2cf0fc48c6a63464386134d32483";
    hash = "sha256-mVaxffcUUoDoHr/OtOwtisqYfmWewaPdU051sPYwSXQ=";
  };
  imageSource = fetchFromGitHub {
    owner = "ROCm";
    repo = "aotriton";
    rev = "c11b5b886a10a00f925f74133d38b3505e67ccd9";
    hash = "sha256-UyasRjAHqCr51daLSivvdTDS2PKZ6mMCuqasqgm3JjA=";
  };
  build = { images }:
    stdenv.mkDerivation {
      pname = "granite-aotriton-${if images then "images" else "shim"}-source";
      version = "0.14.50";
      src = if images then imageSource else shimSource;
      patches = lib.optionals images [
        ./aotriton-targeted-backends.patch
        ./aotriton-forward-target.patch
      ];
      nativeBuildInputs = [
        cmake ninja pkg-config (if images then imagePython else codegenPython)
      ];
      buildInputs = [ hipRuntime xz ];
      env = {
        AOTRITON_CI_SUPPLIED_SHA1 = if images
          then "c11b5b886a10a00f925f74133d38b3505e67ccd9"
          else "7a6963a7265d2cf0fc48c6a63464386134d32483";
        AOTRITON_GIT_TREESHA1 = if images
          then "25d66e23104aab7a2492d40d1d326499d224dc88"
          else "b8644fe46ff3325979620430080e10e32c2c7db2";
        ROCM_PATH = "${hipRuntime}";
        PIP_NO_INDEX = "1";
        TRITON_STORE_BINARY_ONLY = "1";
      } // lib.optionalAttrs images {
        # The unchanged reference shim rounds the three actual model head
        # sizes 64/72/128 to 64/80/128. Preserve every original variant within
        # those heads, including its archive key and tuning/compiler settings.
        AOTRITON_FLASH_BLOCK_DMODEL = "64,80,128";
      };
      postPatch = ''
        # All Python build inputs are declared in the Nix interpreter.  Pip's
        # isolated environment would otherwise try to redownload setuptools.
        substituteInPlace CMakeLists.txt \
          --replace-fail '-m pip install' '-m pip install --no-build-isolation'
      '';
      cmakeBuildType = "Release";
      cmakeFlags = [
        (lib.cmakeBool "AOTRITON_NOIMAGE_MODE" (!images))
        (lib.cmakeBool "AOTRITON_NO_PYTHON" true)
        (lib.cmakeBool "AOTRITON_USE_TORCH" false)
        (lib.cmakeBool "AOTRITON_INHERIT_SYSTEM_SITE_TRITON" true)
        (lib.cmakeBool "AOTRITON_ENABLE_FP32_INPUTS" false)
        (lib.cmakeBool "AOTRITON_TERMINATE_WHEN_GPU_BUILD_TIMEOUT" true)
        "-DAOTRITON_TARGET_ARCH=gfx1151"
        "-DAOTRITON_OVERRIDE_TARGET_GPUS=gfx1151_mod0"
        "-DCMAKE_INSTALL_LIBDIR=lib"
        "-DCMAKE_INSTALL_INCLUDEDIR=include"
      ];
      preConfigure = ''
        export PIP_CACHE_DIR="$TMPDIR/pip-cache"
        export TRITON_HOME="$TMPDIR/triton"
        cmakeFlagsArray+=("-DVENV_DIR=$PWD/build/venv")
      '';
      # Use the upstream exact forward-ZIP target and signature generator.
      # Its manifest includes every original applicable forward variant; the
      # dependency patch replaces global training barriers with the HSACO and
      # AKS2 inputs already declared by those rules.  No compiler timeout or
      # failed kernel may be accepted as an empty image.
      dontBuild = true;
      installPhase = if images then ''
        runHook preInstall
        ninja -j"$NIX_BUILD_CORES" \
          v3src/aotriton.images/amd-gfx115x/flash/attn_fwd.zip \
          v3src/__signature__.json
        mkdir -p "$out/lib/aotriton.images/amd-gfx115x/flash"
        cp v3src/aotriton.images/amd-gfx115x/flash/attn_fwd.zip \
          "$out/lib/aotriton.images/amd-gfx115x/flash/"
        cp v3src/__signature__.json \
          "$out/lib/aotriton.images/amd-gfx115x/__signature__"
        runHook postInstall
      '' else ''
        runHook preInstall
        ninja -j"$NIX_BUILD_CORES" install
        runHook postInstall
      '';
      postInstall = lib.optionalString images ''
        # gfx1151's source predicates reject all FlyDSL and AITER kernels.
        # Verify the build contains no rules for an omitted backend.
        test ! -s v3src/Fly.compile
        test ! -s v3src/Affine.cluster
        test -s "$out/lib/aotriton.images/amd-gfx115x/flash/attn_fwd.zip"
      '';
      meta = {
        license = lib.licenses.mit;
        platforms = [ "x86_64-linux" ];
        sourceProvenance = [ lib.sourceTypes.fromSource ];
      };
    };
  shim = build { images = false; };
  images = build { images = true; };
in
stdenvNoCC.mkDerivation {
  pname = "granite-aotriton-source";
  version = "0.14.50";
  dontUnpack = true;
  dontConfigure = true;
  dontBuild = true;
  # The reference release ships a 7a6963a native shim with c11b5b8 images.
  # Keep both separately pinned source builds, rather than silently rebuilding
  # a different tuning table merely because both trees call themselves 0.14.50.
  installPhase = ''
    mkdir -p "$out/lib/pkgconfig" "$out/share/licenses/granite-aotriton"
    cp -R ${shim}/include "$out/"
    cp -P ${shim}/lib/libaotriton_v2.so* "$out/lib/"
    cp -R ${images}/lib/aotriton.images "$out/lib/"
    cp ${shimSource}/LICENSE "$out/share/licenses/granite-aotriton/"
    cat > "$out/lib/pkgconfig/granite-aotriton.pc" <<EOF
    prefix=$out
    includedir=\''${prefix}/include
    libdir=\''${prefix}/lib
    Name: granite-aotriton
    Description: Source-built AOTriton 0.14.50, exact reference shim/images, gfx1151
    Version: 0.14.50
    Libs: -L\''${libdir} -laotriton_v2
    Cflags: -I\''${includedir}
    EOF
  '';
  passthru = { inherit llvm triton shim images; };
  meta = {
    description = "Source-built native AOTriton 0.14.50 and gfx1151 attention kernels";
    homepage = "https://github.com/ROCm/aotriton";
    license = lib.licenses.mit;
    platforms = [ "x86_64-linux" ];
    sourceProvenance = [ lib.sourceTypes.fromSource ];
  };
}
