The current native NVIDIA path uses NeMo-Speech.cpp's Vulkan SDK. The HIP
Nemotron extension is a useful donor for a future Transcribe port; it does not
support this checkpoint through a configuration flag.

This audit inspected `gufo-extensions/nemotron` revision
`4943388b579b6d15fe78a8a02bf46fa200d94624` (extension 0.4.2), the pinned
NeMo-Speech.cpp revision `abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8`, and the
qualified IQ4_NL decoder at Hugging Face revision
`6a0b4021f8a4d09d2cbc48ef27193564b0c21510`. Its SHA-256 is
`001bea92194596abe971528cf903efe2970f766ac809e4b46381d8567e2dfa30`.
Only GGUF metadata and tensor descriptors were inspected; no inference ran.

| Boundary | Bolt HIP donor | Actual Transcribe decoder |
|---|---|---|
| Blocks / hidden width | 88 / 4096 | 52 trunk plus one MTP / 2688 |
| MoE | Mandatory 1024-wide latent projections | No latent projections; 128 routed experts, routed FF 1856, shared FF 3712 |
| Mamba | Inner 8192, 128 heads, eight groups | Inner 4096, 64 heads, eight groups |
| Embedding | Runtime requires Q8_0 | BF16 |
| Routed experts | Runtime requires IQ2_XXS | IQ4_NL; absent from donor's weight-format binder |
| Mamba projections | Runtime requires NVFP4 | Q8_0 |
| Short router kernel | Width divisible by 1024 | Width 2688 |
| Quantized Mamba group norm | 1024 values per group | 512 values per group |

The exact decoder contains 243 F32, 122 Q8_0, 48 IQ4_NL and four BF16 tensors.
The donor's `config.cpp` rejects MTP and non-Bolt geometry. Its `weights.cpp`
and `engine.cpp` require and execute latent down/up projections, and
`DeviceModel::Upload` enforces the formats above. Long-prefill Mamba also
calls NVFP4 GEMM directly. Removing those guards would leave incompatible
arithmetic and tensor access.

Reusable parts include the state-128/head-64 Mamba recurrence, convolution,
head-128 GQA attention, GEMM/MMQ infrastructure, sampling and recurrent
Verify/Commit rollback. The pinned llama.cpp attention graph confirms the
same NoPE policy. `Session::Append(..., InputRows)` already injects float32
device embeddings for images. Speech could reuse that ingress shape after
defining ownership and transport from the Vulkan encoder; Vulkan device rows
are not HIP pointers. The separate `nemotron_asr` donor is FastConformer/RNNT
0.6B, rather than Transcribe's transformer, speaker branch and CTC alignment.

Bolt's LiLiCorr/DFlash2 is a trained 4096-wide drafter conditioned on selected
Bolt residual layers. It cannot be substituted for Transcribe's own
2688-wide single NextN head. The existing GGUF carries that head, but the HIP
donor implements no MTP. The pinned SDK also sets `mtp_draft=0` outside its
patched CUDA serving path: upstream slot compaction cannot carry the draft
state. Enabling a positive option would provide no Vulkan acceleration.

Preserve the qualified SDK baseline. A future HIP candidate needs a distinct
validated Transcribe profile, non-latent MoE, actual dtype kernels, the two
shape adaptations above, and component/teacher-forced logit parity before
end-to-end quality and speed checks. Speculation comes after that trunk work.
This audit establishes no HIP speed or quality result.

Sources: [HIP donor](https://github.com/gufo-extensions/nemotron/tree/4943388b579b6d15fe78a8a02bf46fa200d94624),
[pinned native SDK](https://github.com/NVIDIA/NeMo-Speech.cpp/tree/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8),
[checkpoint](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-GGUF/tree/6a0b4021f8a4d09d2cbc48ef27193564b0c21510).
