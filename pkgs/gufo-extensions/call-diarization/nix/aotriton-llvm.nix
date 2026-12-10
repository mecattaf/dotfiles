{ lib, stdenv, fetchFromGitHub, cmake, ninja, python313 }:

# The compiler pin in Triton aa3cf1a/cmake/llvm-info.json.  Compiler binaries
# and all kernel images are built from source; the release LLVM tarball is not
# an input.  Flags follow Triton's scripts/build-llvm-project.sh.
stdenv.mkDerivation {
  pname = "granite-aotriton-llvm";
  version = "4611156032e1";
  src = fetchFromGitHub {
    owner = "llvm";
    repo = "llvm-project";
    rev = "4611156032e1ebac68b2b8f6107b1475a7c60800";
    hash = "sha256-Pe9HJInZ7EEqFrsgwTiyBbrBDdz/6QlZ0Phspobxpfo=";
  };
  sourceRoot = "source/llvm";
  nativeBuildInputs = [ cmake ninja python313 ];
  cmakeBuildType = "Release";
  cmakeFlags = [
    "-DLLVM_ENABLE_PROJECTS=mlir;llvm;lld;clang"
    "-DLLVM_TARGETS_TO_BUILD=X86;NVPTX;AMDGPU"
    "-DLLVM_ENABLE_ASSERTIONS=ON"
    "-DLLVM_OPTIMIZED_TABLEGEN=ON"
    "-DLLVM_INCLUDE_TESTS=OFF"
    "-DMLIR_INCLUDE_TESTS=OFF"
    "-DLLVM_INCLUDE_BENCHMARKS=OFF"
    "-DLLVM_ENABLE_ZSTD=OFF"
    "-DLLVM_ENABLE_ZLIB=OFF"
    "-DLLVM_ENABLE_LIBXML2=OFF"
    "-DLLVM_ENABLE_TERMINFO=OFF"
    "-DMLIR_ENABLE_BINDINGS_PYTHON=OFF"
    "-DLLVM_BUILD_UTILS=ON"
    "-DLLVM_INSTALL_UTILS=ON"
    "-DLLVM_DISTRIBUTION_COMPONENTS=llvm-headers;llvm-libraries;cmake-exports;mlir-headers;mlir-libraries;mlir-cmake-exports;lld-headers;lld-libraries;lld-cmake-exports;clang;clang-resource-headers;FileCheck;not;split-file;llc;opt;llvm-config;mlir-tblgen;mlir-translate"
  ];
  # The upstream distribution target builds precisely the declared compiler,
  # headers and libraries. Its default ALL also includes unrelated benchmark
  # and developer utilities; none are inputs to Triton's offline compiler.
  ninjaFlags = [ "distribution" ];
  enableParallelBuilding = true;
  installPhase = ''
    runHook preInstall
    ninja install-distribution
    runHook postInstall
  '';
  meta = {
    description = "Source-built exact LLVM/MLIR compiler for Granite's pinned AOTriton";
    license = [ lib.licenses.asl20 lib.licenses.llvm-exception ];
    platforms = [ "x86_64-linux" ];
    sourceProvenance = [ lib.sourceTypes.fromSource ];
  };
}
