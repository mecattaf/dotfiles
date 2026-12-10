# Independent NVFP4 primitive and final source-filter review

Reviewed `/tmp/reax-nvfp4-native` against the pinned REAX Engine
`2cccfee650459a3f49fdf33cef1080ac12ac55f6`, especially
`engine/fp4_triton.py::_quant16/_store`, `engine/fp4.py`, and the retained
32 Torch-generated fixture cases. Reviewed the final package source filter in
`/tmp/reax-dotfiles-prep/pkgs/gufo-extensions/reax/flake.nix` independently.
No GPU was used and no inference/runtime guards were changed.

## Result

No new high-confidence correctness blocker was found in this isolated primitive.
It remains preparation code, with GPU bit equality and inference qualification
unestablished. It is not referenced by the baseline extension CMake or sources.

The independent CPU rerun on strix-coordinator through target runtime-test passed
all **32 cases / 28,256 BF16 inputs**: packed codes, logical/padded-swizzled scale
bytes, global reciprocal bits and decoded FP32 bits were exact. The current
primitive source/fixture hashes match `evidence/native-quantizer-checks.json`,
and the fixture's source hashes match the pinned official Python files.

## Numerical and geometry checks

- The input contract is already-rounded BF16 bits. Blocks contain 16 adjacent
  values. The host computes the positive finite F32 global reciprocal once.
- Local scale follows the reference operation order: F32 `amax/(6*g)`, clipped
  at 448, E4M3FN rounding, then `max(local*g,1e-30)` for the denominator.
  The code preserves the separate division/multiplication boundaries.
- E4M3FN subnormal spacing and normal-bin rounding match the native Gufo helper.
  E2M1 threshold comparisons use the exact alternating strict/inclusive rules
  that give round-to-nearest-even at all seven midpoints. The sign is `q < 0`,
  so original negative zero produces a positive-zero code as in the source.
- Adjacent even/odd codes occupy low/high nibbles. The standalone decoded result
  retains `(E2M1 * local_scale) * g` rather than reassociating the products.
- Swizzle addressing matches the reference 128-row by 4-group tiles:
  `(row/128,group/4)` selects a 512-byte tile; the interior map is one-to-one.
  Row and group padding are accounted for. The stream first zeroes the complete
  padded scale output and each real group writes exactly one unique scale byte.
  Packed and decoded writes are also disjoint per group.
- Geometry guards reject zero dimensions, K not divisible by16, overflowing
  padded scale geometry, rows*columns overflow and oversized launch grids.
  Calibration rejects nonfinite/nonpositive input scales and nonfinite/zero
  reciprocals or nonfinite `6*g`. A group index is promoted to size_t before
  block/grid multiplication, avoiding the long-input int32 indexing issue.
- All output buffers are required. Their capacities, correct device pointers,
  alignment, non-overlap and finite BF16 contents remain explicit caller
  preconditions. The launcher cannot establish these from raw pointers and does
  not scan device input on the host. Normal asynchronous HIP errors still need
  a later stream synchronization in the future numerical probe.

The CPU executable sets FE_TONEAREST explicitly and compiles with strict
floating arithmetic. The HIP object was compiled with strict arithmetic and
IEEE denormal preservation; its LLVM inspection records ordinary fdiv without
fast/fpmath flags. This does not prove that the final GPU division/rounding path
matches NVIDIA div_rn on edge cases. The existing declaration of
`__ocml_div_rte_f32` is not usable in the pinned device bitcode; avoiding that
unresolved symbol is correctly documented, not a GPU parity result.

## Attribution and scope

The NOTICE identifies Gufo's DeepSeek E4M3/E2M1 helper origin at the exact pinned
revision and the REAX quantizer/scale-addressing source. The corresponding MIT
licences and copyright notices are retained. The primitive does not implement
Blackwell block-scaled FP4 matrix multiplication, GEMM accumulation or the
release's fused normalization/activation/residual kernels. Connecting it to a
model before those separate checks would overstate what has been demonstrated.

## Final package source filter

The filter selects root `extension.cmake`, `extension.json`, `LICENSE`, `NOTICE`,
the complete `src/` tree and the complete `LICENSES/` tree. It excludes receipt,
documentation, tools, fixture/test and preparation directories from the module
build input. Keeping the standalone Nix flake outside the filtered module input
is correct: the native module builder consumes source/metadata directly.

Independently recomputed the selected inventory:

- **94 selected files**, matching both `built_source_sha256` and
  `root_source_sha256` in `evidence/native-package-build.json` byte for byte.
- **34 direct CMake source inputs**, all present and retained by the filter.
- **All eight declared licence paths** exist and are retained, including the
  six nested LICENSES texts and the root LICENSE/NOTICE.
- No evidence/test/tool/preparation file enters the selected inventory.

The receipt identifies package
`/nix/store/kyqm8c0sjsc6g52vbmbdjlb6w1i7g28f-gufo-with-extensions-0.41.0`
and a 22,527,496-byte module with SHA256
`64c1aafbeb3f314544267b6c94102635c54227830db01f2a110396246b6cf38b`.
This verifies source/bundle consistency, not GPU behavior or a model-quality score.
