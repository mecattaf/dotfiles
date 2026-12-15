# Numerical policy

This extension reads the official REAX-1.4 files and never writes a derived weight file.
This page states what precision each member runs in. Measured agreement with the reference
and the cost of each choice are in [QUALITY.md](QUALITY.md); nothing here is a quality claim.

## What runs

| Member | Weights as shipped upstream | Precision used | Kept in higher precision |
| --- | --- | --- | --- |
| Utopia | BF16 safetensors | Q8_0 on the 410 dense projections, quantized at load | embedding (BF16), norms and the 255-row decision readout (FP32) |
| D3-Ultra | BF16 safetensors | Q8_0 on the dense projections of the conservative map, quantized at load after the layout transforms | the protected tensors of that map, and the FP32 readout |
| Karpo | compressed-tensors NVFP4 | the packed E2M1 values and E4M3 block scales used as published, through an F16-WMMA GEMM (W4A16: 16-bit activations) | embedding, norms, readout |

No FP8 and no BF16 profile ships. The trained decision readout of every member is used
byte for byte in FP32.

## Q8_0 at load

The block format is GGUF Q8_0: 32 values per block, a binary16 scale and 32 int8 values.
The encoder follows `llama-quantize` (`quantize_row_q8_0_ref`): scale = max|x| / 127 in FP32,
q = round(x / scale), the scale stored through round-to-nearest-even binary16. BF16 input is
widened exactly to FP32 first. The result is meant to be byte-identical to the offline tool's output; the loader tests
check that tensor by tensor (see QUALITY.md).

## Karpo

The NVFP4 weights are not decoded to another format on disk. Each E2M1 x E4M3 product is exact
in FP16, so the GEMM reproduces the published weights without a second approximation. Activations
stay 16-bit; the release's W4A4 activation rounding is not applied unless QUALITY.md says it was
measured and enabled.

## Compile options

HIP kernels where the rounding order is part of the contract (attention, GEMV, MoE, D3) are
built with `-fno-fast-math -ffp-contract=off`; see the README.
