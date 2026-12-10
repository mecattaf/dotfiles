# Native Gufo build and CPU checks

Stage this directory on `strix-coordinator` under `/tmp`. Before every Nix
build, check `df -h /nix` there and stop below 25 GB free. Build on compute:

```sh
nix build --cores 2 --max-jobs 1 --no-link --print-out-paths .#default
```

The flake uses Gufo's `withExtensionModules` with its pinned `release` package.
It reuses the Gufo 0.41.0 executable and builds the native REAX shared module
against that executable's own SDK. Gufo checks the source API version and
records the matching executable build ID. The resulting package selects the
immutable Nix extension store through Gufo's native package helper. It does
not start a model or change a service.

The extension input uses Nix's native `builtins.path` filter: compiled `src/`,
`extension.cmake`, `extension.json` and all retained licences. Test fixtures,
receipts, documentation and the standalone CPU CMake project do not become
module inputs, so recording results does not change the module derivation.
The pinned helper interpolates each extension source path directly into
`gufo extension install`; it accepts this filtered path without extra glue.

Gufo's module builder honors `CMAKE_BUILD_PARALLEL_LEVEL`. The extension also
uses Ninja's native compile pool to honor `NIX_BUILD_CORES` in Nix's module
derivation, which has no CMake setup hook. The command above therefore bounds
the heavy C++/HIP compilation while another workload holds the GPU.

For a source iteration with an already installed matching Gufo and SDK, use a
private extension directory on compute. Run the native installer through the
target's `runtime-test`, with no GPU device option:

```sh
runtime-test -- env \
  GUFO_EXTENSIONS_DIR=/tmp/reax-module-check \
  GUFO_SDK_DIR=/absolute/path/to/the/matching/gufo/sdk \
  CMAKE_BUILD_PARALLEL_LEVEL=2 \
  /absolute/path/to/pinned/gufo extension install --yes /tmp/reax-source
```

`--yes` acknowledges that this local preparation has not been reviewed in the
public extension registry. Its scope is the private directory named above.
The installed module can be checked without GPU devices:

```sh
runtime-test -- env GUFO_EXTENSIONS_DIR=/tmp/reax-module-check \
  /absolute/path/to/pinned/gufo diagnose --section extensions --json
```

The standalone `CMakeLists.txt` builds the CPU mixture and JSON rendering probes.
It requires the pinned Gufo source directory and built Rust JSON archive.
`REAX_BUILD_METADATA_PROBES=ON` additionally builds the D3 artifact and Gemma
sidecar probes with explicit `GUFO_CORE_LIBRARY` and `GUFO_PLATFORM_LIBRARY`
archives. The Gemma artifact probe calls the actual native
`ModelWeights::Bind`, validates sidecar ordering and checks the trained F32
readout without allocating GPU memory. The sidecar differential test is
`tools/dev-tests/differential_sidecar.py`.
All executable checks run through `runtime-test` on compute.

Compilation, module loading and CPU metadata checks do not qualify GPU outputs,
quality, latency or memory. GPU qualification requires the existing shared GPU
lock and the explicit device option of the target's `runtime-test`.
