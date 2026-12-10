# REAX native preparation

This package is a compiled C++20 preparation library against Gufo's public
decision capability. It does not register a provider, load model weights or
execute a model. Three native member scorers remain to be implemented.

Implemented: released three-member/equal-weight contract, per-option probability
validation and mixing, choice tie behavior, score expectation, noul probability,
calibrated FP32 readout math, text/image refusal, request-level coverage, planning
before execution, runtime-error propagation, serialized Gufo DecisionRunner
integration, and explicit Gemma/D3 attention visibility.

Gemma global attention is bidirectional; sliding attention is causal with a
1024-position window. Branches see shared context and themselves; context sees
itself. D3 full attention uses prefix-bidirectional visibility; its recurrent
linear-attention computation remains causal. These contracts are not themselves
GPU attention kernels.

The probability calculations use host arithmetic and require numerical tolerance
against the released FP32 GPU implementation. Successful CPU checks establish no
backbone parity, GPU inference capability, quality or performance.

Build on compute with Gufo commit
`06aea4c2a05a199eb053e10a14ec6ee4b858673f`:

```sh
cmake -S . -B build -DGUFO_SOURCE_DIR=/path/to/pinned/gufo
cmake --build build --parallel 2
ctest --test-dir build --output-on-failure
```

`reax_core_probe` reads one JSON object per line, with `request` and `parts`
(`name`, positive `weight`, `distributions`). This is an offline numerical probe,
not an inference adapter. `evidence/` contains reproducible build results.
