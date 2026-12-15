# Isolated NVFP4 activation rounding preparation

This is a numerical primitive for a future fidelity pass. It is not registered
with Gufo and is not connected to the native REAX reference provider.

The current pinned Gufo has NVFP4 weight support, but not this exact calibrated
activation contract. Inkling2 quantizes activations to int8 plus a residual;
DeepSeek's FP4 fake quantizer omits REAX's calibrated global reciprocal and uses
a different minimum scale. We reuse DeepSeek's E4M3FN representation helpers,
then apply the released REAX E2M1 tie rules and scale addressing. See NOTICE.

`src/quantize.hpp` is shared by the CPU probe and HIP kernel. Inputs are finite
BF16 values, grouped by 16. The checkpoint's positive finite F32 input global
scale is inverted once in F32. Each group's local scale is E4M3FN, clipped at
448. The code preserves the released division order, clamp at 1e-30, E2M1
round-to-nearest-even thresholds, `q < 0` sign rule, adjacent nibble packing and
128-by-4 blocked scale layout. The diagnostic decoded output uses
`(E2M1 * local_scale) * global_reciprocal` in that order. Padded scale bytes are
zeroed. Finite BF16 inputs and non-overlapping correctly sized buffers are
caller preconditions; the launcher validates geometry and calibration.

The 32 fixture cases contain 28,256 BF16 inputs. Their CPU reference uses the
author's Torch E2M1 selector and swizzle, with F32 operations corresponding to
`fp4_triton._quant16`. Packed codes, logical and padded-swizzled scale bytes,
global reciprocal bits and decoded F32 bits match exactly in the CPU probe.
The fixture SHA256 is
`0db2477538514d63dd6ef6d30cd6d3a01aaacf0483f74571b33a2f37dba2da53`.
The fixture generator is retained by the parent preparation under
`tools/generate_nvfp4_goldens.py` from the model scout.

The HIP kernel compiled to a complete gfx1151 offload object with the pinned
ROCm toolchain. It has not been run on a GPU. Strict device LLVM retains plain
F32 `fdiv` operations without fast flags or `fpmath` tolerance metadata. The
ROCm header declares `__ocml_div_rte_f32`, but the matching device bitcode does
not define it; that unusable symbol is deliberately avoided. GPU bit equality
must be measured before this primitive is connected to inference. This code
does not establish Blackwell FP4 MMA, fused activation/norm/residual, GEMM or
end-to-end score equivalence.

Build the CPU oracle against the pinned Gufo source and existing Rust archive:

```sh
cmake -S . -B build-cpu -G Ninja \
  -DGUFO_SOURCE_DIR=/tmp/reax-gufo-sdk \
  -DGUFO_RUST_LIBRARY=/var/tmp/gufo-unlimited-svg/build/intree/src/platform/ffi/rust_bundle/cargo/checked/libgufo_rust.a
cmake --build build-cpu --parallel 2
runtime-test -- build-cpu/nvfp4_cpu_probe tests/static-goldens.json
```

Compile HIP only, without executing the kernel:

```sh
clang --rocm-path="$ROCM_ROOT" --rocm-device-lib-path="$ROCM_DEVICE_LIB_PATH" \
  -D__HIP_PLATFORM_AMD__=1 -std=c++20 --offload-arch=gfx1151 -xhip \
  -c src/activation.hip -O2 -fno-fast-math -ffp-contract=off \
  -fdenormal-fp-math=ieee -Isrc -o build-cpu/activation.hip.o
```

On NAS, stage this directory to compute and invoke these commands through
`fleet-exec`; runtime checks must use the target's `runtime-test`. No GPU lock
was acquired during this preparation.
