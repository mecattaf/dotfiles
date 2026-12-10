# Native speech implementation donors and boundaries

Reviewed 2026-12-10. This is a source map, not a quality or speed result.

| Donor | Concrete reuse | Boundary checked in source |
| --- | --- | --- |
| [Tom's Granite extension](https://github.com/mecattaf/granite-gufo-extension/tree/bbb2157d8d72182dd72f59cc7f75ba39571609a0) | One bundle with multiple provider targets, original HF safetensors, bounded metadata discovery, public extension headers, component goldens and native GPU execution. | IBM Granite attention/scaling and trained MTP heads do not establish Qwen2.5 compatibility. |
| [Gufo Qwen3-ASR at v0.41.0](https://github.com/gufo-org/gufo/tree/06aea4c2a05a199eb053e10a14ec6ee4b858673f/src/models/qwen3_asr) | Dense GQA BF16 decoder scheduling, gfx1151 fused decode GEMV, deterministic argmax, hipBLASLt prefill, bounded native cancellation. Adapted into bundle-owned Microsoft code with its MIT attribution. | VibeVoice uses ordinary Qwen2.5 QKV bias, no Q/K norm,3584 hidden,28Q/4KV heads. The donor's QK norm and model-specific heuristic rank are changed explicitly. |
| Gufo host `src/models/qwen` at06aea4c2 | General ideas for embedding injection and chunked prefill. | Its5120 probe, doubled gated-Q projection and mandatory Q/K norms describe Qwen3.5/3.8. Relaxing the model probe would produce an incompatible implementation. No private host C++ ABI is used by this bundle. |
| [Native nemotron_asr](https://github.com/gufo-extensions/nemotron_asr) | Live capability contracts, callback/cancellation handling and specialized native GPU execution examples. | This is0.6B FastConformer/RNNT, not the selected30B Nemotron3.5 Transcribe. Its stateful live-audio implementation cannot be advertised for SALM merely because both are NVIDIA models. |
| [Native nemotron](https://github.com/gufo-extensions/nemotron) | gfx1151 NVFP4/IQ2 expert kernels, Mamba replay/snapshot and exact speculative verification are useful future HIP donors. | Bolt requires88layers/hidden4096/Mamba8192/latent-MoE1024. Transcribe has52layers/hidden2688/Mamba4096 without that latent routing. Its IQ4_NL artifact is not accepted by the Bolt expert loader. The trained DFlash drafts are not interchangeable. |
| [NVIDIA NeMo-Speech.cpp abb0523](https://github.com/NVIDIA/NeMo-Speech.cpp/tree/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8) | Native in-process public C SDK for NVIDIA; source-backed structured activity, alignment, cancellation and executed-device proof. | Selected SALM receives whole audio. Text callbacks are generated-output streaming, not incremental audio. MTP/DFlash2 fast paths require CUDA SM80+; Vulkan disables them. Current official main was still this commit when checked. |
| [llama.cpp VibeVoice audio graph](https://github.com/ggml-org/llama.cpp/blob/master/tools/mtmd/models/vibevoice-asr.cpp) | Independent reference for causal dual ConvNeXt layout and summed acoustic/semantic connectors. | It explicitly skips acoustic VAE noise for determinism. The native Microsoft implementation preserves sigma-VAE sampling; diagnostics replay actual captured official noise so arithmetic and PRNG differences are separate. |
| [vibevoice.c DFlash2 at998aafe6](https://github.com/Ar4ikov/vibevoice.c/tree/998aafe6cfb4b6960ef1ae66af347eae54d946d4) | Concrete five-layer drafter graph, target-layer taps, dynamic convolution, selector and accepted-prefix/cache-frontier contract. MIT attribution is retained in the optional native work. | The donor is CUDA/FP16 and was trained on an AWQ target. Its kernels and final-stop policy cannot be dropped into the original BF16 HIP target. Exact target verification, not proposal similarity, protects transcription output. |

NVIDIA's pinned llama submodule is bd4f514db14d87fded667787a7a963bfbaa98e89.
[NeMo-Speech.cpp issue98](https://github.com/NVIDIA/NeMo-Speech.cpp/issues/98)
reports a HIP speaker-state ARGSort fallback/hang on that pin, with a specific
newer llama kernel correction. That is a concrete compatibility fix to audit
for a HIP engine; it does not add Vulkan/HIP MTP or qualify a different GPU.

Microsoft's selected original HF checkpoint is
f22241c2062b3b25272bf117397e03d73381037a. Its native implementation uses
24 kHz input, hop3200, both causal encoders and original BF16 tensors. Noise
sampling defaults to enabled with an explicit seed. The official HF
`get_audio_features(sample=False)` also supports deterministic encoder means;
the native `--vibevoice-noise-mode mean` exposes this exact optional control.
A stateless Philox/Box-Muller
stream preserves the documented distribution and BF16 operation boundaries;
it does not claim the same random-number indexing as PyTorch ROCm.
`vibevoice_native_golden.py` captures the actual official additive noise for
component comparisons. End-to-end transcription/diarization quality remains
a separate gate before installation or community publication.

The exact optional DFlash2 checkpoint and files are recorded in
`vibevoice-dflash2-lock.json`. The actual header has 82 tensors plus metadata,
with hidden size 3584, five layers, taps 1/7/13/19/25, block size 8 and an I32
draft vocabulary of 32768 unique target IDs. Its training target's complete BPE vocabulary, merges and
special-token spellings match the selected HF tokenizer. Its reduced draft
vocabulary includes im_end 151645 but omits actual HF EOS 151643: that EOS must
remain available to full-vocabulary target verification and bonus selection.
It is never replaced with the drafter's termination policy.

The native HIP block-projection foundation passed 42 explicit GPU bitwise
checks against unchanged M1 projection arithmetic: rows 2..8, fused Q/K/V and
gate/up, full target head and partial LDS/output tails. Kernel-only event
timings are retained in the benchmark receipt; these are not an end-to-end
DFlash speed claim. The complete native proposal graph now passes exact
target-row logits for B1/2/4/8 and complete generated-ID parity on 3s, 75s and
300s recordings, including actual target EOS. Verification keeps canonical
one-query AOTriton dispatch per row; the accepted prefix commits target and
draft KV/taps together while leaving the last selected token unfed. The
300s mean/AOT control retains all 2596 target IDs and byte-identical raw output
to the qualified HTTP result. Generation takes 183.892s plain versus 89.646s
with DFlash (2.05x); complete fresh-process time is 194.350s versus 107.000s
(1.82x). These are finite component measurements, not a claim about all audio
or the server route. Receipts are `runs/vibevoice-dflash-r12-{short-r2,boundary-r1,primary-r1}`.
The optional graph stays off unless `--vibevoice-draft` names the pinned
checkpoint, and requires AOTriton target attention. A native optional model
component can supply its single safetensors file: exact 82 tensor names,
shapes, dtypes and unique I32 vocabulary are checked independently of the
target config. Directory mode also validates the drafter's own config.
The single-file runtime probe passes exact prefixes for output budgets
1/2/7/8/9/15/64, actual EOS, cancellation followed by clean reuse, and tight
context fallback. Each successful request leaves the committed frontier at
prompt length plus selected output length minus the unfed anchor. The
corresponding receipt is `runs/vibevoice-dflash-r14-runtime-r1`.

Full references and native HTTP requests need the same actual input boundary.
HTTP `server::ResampleMono` uses the pinned 48-tap C++ Hann-sinc implementation;
public `core::Resample` uses Rust's Kaiser/polyphase/FFT implementation. Both
produce 24 kHz samples, but they are not byte-identical. The benchmark-only
`vibevoice_http_input_trace.cpp` captures the actual HTTP normalization and
lossless float-WAV roundtrip before RMS/peak normalization and BF16 storage.
Private host headers are confined to this diagnostic; the extension uses the
public SDK. Waveform and additive-noise replay remove these confounds from
matched reference comparisons.
