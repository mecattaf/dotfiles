# REAX 1.4 for Gufo

A [Gufo](https://github.com/gufo-org/gufo) extension that runs the REAX-1.4 decision
ensemble natively on the GPU of AMD Strix Halo (gfx1151). It serves the official
[decisionmodels/REAX-1.4](https://huggingface.co/decisionmodels/REAX-1.4) release files:
three members (Utopia, Karpo, D3-Ultra) stay resident in one process and answer every
request together through Gufo's decision API.

This is an independent port. It is not affiliated with decisionmodels or the model makers.

> **Status.** Version 0.1.0. Measurements, receipts and what was not verified are in
> [docs/QUALITY.md](docs/QUALITY.md). Only Linux x86-64 with gfx1151 and Gufo 0.41.0
> (extension API 0.3.76) is covered.

## Install

```sh
gufo extension install https://github.com/mecattaf/reax-gufo-extension@<commit> --yes
gufo model install reax-1.4
```

The extension builds a HIP module on install. The model install downloads about 135 GB
from Hugging Face (resumable, pinned by revision and SHA-256 in `models.lock.json`).

## Use

```sh
gufo decide --model <model-directory> --request request.json
gufo serve decision --model <model-directory>
```

`<model-directory>` is the directory `gufo model install` reports for `reax-1.4`.

`serve decision` offers the `/v1/systemone` endpoint. Requests use the Choice, Noul and
Score forms described in [docs/MODEL-CONTRACTS.md](docs/MODEL-CONTRACTS.md).

## Memory budget

All three members load when the runner starts and stay loaded. Measured on gfx1151: 78.66 GiB of
GPU-visible memory after load and 87.96 GiB at the peak of a 32,768-token Gemma pass (see
[docs/QUALITY.md](docs/QUALITY.md), section 5), plus the 2 GiB of headroom each request is
admitted against. A request that does not fit is refused
as a whole with an error; it never returns a partial answer. Unload is by process exit
(for example the supervisor's idle timeout).

## Precision

- Utopia and D3-Ultra: Q8_0 on the dense projections, quantized at load from the official
  BF16 safetensors; embeddings, norms and readout heads stay in higher precision.
- Karpo: the official NVFP4 weights, used as published.
- No FP8 and no BF16 profile ships. See [docs/QUANTIZATION.md](docs/QUANTIZATION.md).

A cold load reads and quantizes the official files, so it takes longer than loading
pre-quantized files.

## Limits

- gfx1151 only; one request at a time per process.
- Gemma members accept at most 32,768 tokens; longer D3-only requests need a larger
  `--context`.
- Text Choice, Noul and Score only. D3 Box and Track are not included.
- Input a member cannot take gives partial coverage, reported in the answer.

## Compile options

The HIP sources are built with two option sets, chosen per file in `extension.cmake`:

- `-O3 -ffast-math -fno-finite-math-only` for the GEMM and candidate kernels that are
  insensitive to reassociation and were checked against the reference.
- `-fno-fast-math -ffp-contract=off` for attention, GEMV, MoE and the D3 kernels, where the
  published rounding order is part of the contract.
- `-fno-slp-vectorize` for the quantized prefill GEMM, whose vectorized form miscompiled.

## Build requirements

ROCm HIP and hipBLAS, reached as the imported targets `hip::host` and `roc::hipblas`
(plus `Threads::Threads`). The manifest's `packages` field names only pkg-config modules,
so `extension.cmake` checks these targets at configure time and stops with a clear message
if the Gufo SDK did not find them.

## Gufo compatibility

Built and tested against Gufo 0.41.0 (API 0.3.76). The module uses public `<gufo/ext/...>`
headers and, with disclosure, experimental and family headers. The generated list is
[docs/HEADERS.md](docs/HEADERS.md). No upper `api_version` bound can be set yet.

## Tests

`ctest -L reax -LE gpu` runs the CPU tests; `ctest -L gpu` needs the model files and
`REAX_TEST_MODEL_ROOT` pointing at them, and skips (code 77) without it.

## Provenance

Third-party code and the weight licences are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
and [NOTICE](NOTICE). The Gemma donor's record is `src/gemma/donor/VENDORED.md`.

## License and maintainer

MIT for this extension's source ([LICENSE](LICENSE)); third-party files keep their own
licences ([LICENSES](LICENSES)). Weights are Apache-2.0 and are not redistributed.
Maintainer: @mecattaf.
