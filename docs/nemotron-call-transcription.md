# Call diarization through Gufo

`call-diarization` bundles NVIDIA Nemotron 3.5 Transcribe and Microsoft
VibeVoice-ASR in one native Gufo extension. Microsoft's separate Streaming-7B
checkpoint is also implemented. The models retain separate providers and raw
outputs: disagreement does not establish which transcript is correct.

The implementation follows the Granite and Unlimited-SVG qualification
approach: inspect native donors, preserve the selected checkpoint's contracts,
compare components against the original implementation, then score complete
public recordings through the actual packaged client. Component parity and
successful GPU execution do not substitute for diarization quality.

## Current qualification

| Provider | Execution | Output | Status |
| --- | --- | --- | --- |
| `nemotron-transcribe` | Native NVIDIA C SDK, Vulkan | Overlapping speaker activity, transcript and aligned word times | Whole recording and independent heldout passed the actual packaged producer |
| `vibevoice-asr` | Native HIP, original BF16 tensors | Native timestamped utterances, speaker labels and rich events | Five-minute overlap producer passes; whole and heldout decode valid output but require attribution review |
| `vibevoice-asr-streaming` | Native HIP, original BF16 tensors | Live audio, incremental text and coarse chunk bounds | Live API/CLI/WebSocket/HTTP work; four-speaker diarization fails in both native and original implementations |

strix-coordinator has run this configuration since 2026-12-10 (switched to
`6fcc7a25`, merged as #854). NVIDIA is the post-call default. Offline Microsoft
is an explicit `--asr-model vibevoice-asr` alternative (mean noise, AOTriton,
DFlash2 draft) whose whole-call results come back for attribution review.
Streaming stays disabled. A compiled provider is not evidence that a route is
enabled.

Production check on the deployed client and llama-swap route (default prompt,
one speaker mapping per fixture, overlap included):

| Model | Fixture | Outcome | DER (0 / ±250 ms) | cpWER | Time |
| --- | --- | --- | --- | --- | --- |
| NVIDIA | whole 1049 s | qualified canonical | 21.47% / 13.74% | 11.08% | 78 s |
| NVIDIA | heldout 600 s | qualified canonical | 24.62% / 16.40% | 21.51% | 39 s |
| NVIDIA | overlap 300 s | qualified canonical | 29.36% / 22.73% | 16.76% | 26 s |
| Microsoft | overlap 300 s | qualified canonical | 37.89% / 29.43% | 20.70% | 97 s incl. load |
| Microsoft | whole 1049 s | review candidate | 28.61% / 18.30% | 20.58% | 444 s |
| Microsoft | heldout 600 s | review candidate | 31.40% / 21.24% | 25.59% | 178 s |

Every run verified GPU execution of encoder and decoder with no CPU fallback
and left no proxy upload files. Each Microsoft review candidate has one
speakerless segment.

No community release has happened. Registry submission waits for the
timed-speaker ASR contract to land in upstream Gufo; the first release will
carry the NVIDIA provider only, without Streaming-7B.

The package reuses Gufo v0.41.0 at
`06aea4c2a05a199eb053e10a14ec6ee4b858673f`, with the typed ASR contract in
[gufo-segments.patch](../tools/diarization-bench/gufo-segments.patch), extension
API **0.3.78**. The speech package enables HIP for Microsoft and disables the
retired NPU runtime. NVIDIA declares `serving.hip=false` and uses its native
Vulkan backend. The existing text Gufo package is unchanged.

## NVIDIA model, quality and precision

The default is the official
[Nemotron 3.5 Transcribe IQ4_NL/F16 pair](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-GGUF/tree/6a0b4021f8a4d09d2cbc48ef27193564b0c21510),
about 22 GB, pinned by sizes and SHA-256 values in
[the catalog](../lib/nemotron-speech-models.json). The engine is
[NeMo-Speech.cpp 0.3.1](https://github.com/NVIDIA/NeMo-Speech.cpp/tree/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8),
with llama.cpp at `bd4f514db14d87fded667787a7a963bfbaa98e89`.
The SDK runs inside Gufo; inference launches no Python worker or helper server.

The native default applies NeMo's frozen CallHome hysteresis and padding to
Transcribe 3.5's genuine 10 ms speaker probabilities. It leaves words and
speaker labels unchanged. `--nemotron-speaker-segments native` preserves the
initial 0.5-threshold activity for reproducibility. This recovered most of the
benefit initially sought from adding a separate Nemotron 3 diarizer.

| Complete fixture, overlap included | Original activity DER / ±250 ms | CallHome activity DER / ±250 ms |
| --- | ---: | ---: |
| ES2004a, 1,049.35 s | 27.24% / 24.98% | **21.47% / 13.74%** |
| Independent IS1009a, 600 s | 26.63% / 23.81% | **24.62% / 16.40%** |

Both final packaged runs found four speakers, accounted for the full input,
proved encoder and decoder GPU execution, and passed canonical publication.
Their `gufo-nix-callhome-*-r1` requests accidentally supplied the generic
business context twice through the benchmark's extra-hotwords argument.
Their activity scores remain useful, but transcript scores and timings are
excluded from matched comparisons. The normal packaged client supplies its
context once.

Higher-precision controls are complete. All six matched decoder requests use
the same native binary, source-derived pair ID, fixed F16 encoder, prompt,
context, temperature, output budget and scoring protocol:

| Decoder | Five-minute crop cpWER / tcpWER | Whole cpWER / tcpWER | Peak device GTT |
| --- | ---: | ---: | ---: |
| IQ4_NL | 17.04% / 18.59% | **10.86% / 13.31%** | **22.83 GB** |
| Q8_0 | 16.76% / 18.31% | 11.23% / 13.61% | 37.51 GB |
| BF16 | 16.62% / 18.03% | 11.46% / 13.72% | 66.46 GB |

These results support keeping IQ4_NL/F16 as the practical default. Higher
precision improved the crop by two or three word errors, but did not improve
the whole recording. The crop is contained in the whole meeting; this is not
universal noninferiority proof. Native F32-mode encoder controls also failed
to improve DER on either whole or heldout. Full tensor comparisons, tiny
source-conversion differences, exact results and limitations are retained in
[precision-control.md](../tools/diarization-bench/precision-control.md).
Cold starts and competing CPU work differed, so these runs do not establish
isolated speed ratios between precision profiles.

NVIDIA's Vulkan backend disables MTP and DFlash2. The vendor's compatible
speculation implementation requires patched CUDA/SM80+ code. Gufo's Bolt
LiLiCorr draft and kernels target different model geometry; they cannot be
enabled for Transcribe by relaxing a probe. The shipped MTP head is retained.
No NVIDIA speculative acceleration is advertised on this AMD backend. See
[nvidia-hip-boundary.md](../tools/diarization-bench/nvidia-hip-boundary.md).

The standalone Nemotron 3 diarizer was measured separately. It supplies no
transcript. Combining its activity with unchanged Transcribe 3.5 words needs a
separate global mapping and quality gate; naive per-word reassignment worsened
attributed word errors. It is not a production dependency of this extension.

## Microsoft fidelity and task gates

Offline uses original
[VibeVoice-ASR-HF BF16](https://huggingface.co/microsoft/VibeVoice-ASR-HF/tree/f22241c2062b3b25272bf117397e03d73381037a),
24 kHz input, both causal audio encoders, Qwen2.5 geometry, and its own
checkpoint tokenizer. There is no Microsoft weight quantization. Sampling
remains the original default; `--vibevoice-noise-mode mean` exposes the
original implementation's explicit `sample=False` encoder control.

The initial native eager path produced malformed long outputs despite close
component comparisons. The successful original reference actually dispatched
Transformers SDPA to FlashAttention on this device. Native
`--vibevoice-attention-mode aotriton` reuses Tom's Granite AOTriton adapter and
pinned native dependency; it changes no weights. Eager and FP32 math modes
remain explicit diagnostic controls. Seeds alone do not match random draws
between native and Torch runtimes: reference controls replay the actual input
samples and additive noise, or compare the explicit encoder means.

On the exact HTTP-normalized five-minute overlap input, using the same single
English business context and deterministic encoder mean:

| Implementation | Completion | Speakers | DER / ±250 ms | cpWER |
| --- | --- | ---: | ---: | ---: |
| Original Transformers SDPA | Valid, EOS | 4 | 37.51% / 29.42% | 21.41% |
| Native Gufo AOTriton | Valid, EOS | 4 | 37.89% / 29.43% | **20.70%** |

The native result passed the actual packaged call producer and both HIP
execution proofs. Its request took 243.34 s, versus 200.74 s of generation for
the original control; these have different timing boundaries and token counts,
so they do not establish an engine speedup. Evidence is named
`gufo-vibevoice-aot-mean-overlap-r1` and
`vibevoice-matched-http-mean-sdpa-r1`.
That primary run used the native empty host with its matching SDK and a
separately installed source-`1f96990c` module, SHA-256
`4c329b46ab0db90103970d94887bd7a8343c1141fa0365e46ecb27a15971af59`.
It is not a runtime qualification of the integrated binary below.

The actual integrated Nix binary also completed both longer fixtures with
valid JSON, genuine EOS, four known speaker labels and both HIP execution
proofs:

| Native AOTriton/mean fixture | DER / ±250 ms | cpWER | HTTP request |
| --- | ---: | ---: | ---: |
| Whole ES2004a, 1,049.35 s | 28.61% / 18.30% | 20.58% | 675.68 s |
| Independent IS1009a, 600 s | 31.40% / 21.24% | 25.59% | 385.12 s |

Each includes one speakerless `[Unintelligible Speech]` segment. This is outside
the frozen six-event policy, so the client correctly refused canonical
publication. The valid responses are retained as unqualified candidates; no
speaker was invented and the tag was not added to the whitelist. Scoring uses
an explicit unattributed stream, with a separate check proving it receives no
reference-identity credit in either DER or cpWER. Full input coverage, the
unknown row and all lexical content remain in the score. These are native
task measurements, not passing whole-recording publication gates.

The outputs contain 7,425 and 4,049 generated tokens respectively. Exact
requests use the same one-copy English business context, context 32768 and
the packaged duration-derived output budget. The immutable source responses,
failed producer receipts and derivative candidate scores are retained under
`gufo-vibevoice-nix-aot-mean-{whole,heldout}-r1` and
`gufo-vibevoice-nix-aot-mean-{whole,heldout}-candidate-r2`.
Exact hashes, runtime proof and metrics are in
[vibevoice-native-results-r1.json](../tools/diarization-bench/vibevoice-native-results-r1.json).

Earlier original BF16 references used empty context and sampled features:
whole ES2004a DER 28.32% / 18.06%, cpWER 19.07%; heldout IS1009a DER
30.64% / 20.36%, cpWER 25.07%. These are retained reference results, not matched
comparisons to the newer context/mean native configuration. Neither vendor
wins every diarization metric under every measured protocol.

The optional compatible VibeVoice DFlash2 path now uses original BF16 weights
and native HIP with exact full-vocabulary target verification. Block
projections passed 42 bitwise checks; target B1/2/4/8 raw logits match ordinary
M1. All generated IDs including actual EOS match on 3 s, 75 s and 300 s inputs.
The five-minute plain output is also byte-identical to the qualified HTTP raw
response despite the larger context allocation.

On that five-minute mean-mode diagnostic, generation took 183.89 s plain and
89.65 s drafted (2.05×). Fresh diagnostic processes took 194.35 s and 107.00 s;
this is not a final HTTP speed claim. Separate GPU checks passed real
single-file loading, budgets 1/2/7/8/9/15/64, exact committed cache frontiers,
cancellation followed by clean reset, actual EOS and near-context ordinary
fallback. Drafting stays optional and requires AOTriton. Gufo's native
`model install vibevoice-asr --component draft` installs its pinned sidecar;
the caller passes the printed absolute `--vibevoice-draft` path. No custom
downloader is introduced. Final integrated HTTP qualification remains separate.

## Live audio

Streaming-7B is a different checkpoint at
`microsoft/VibeVoice-ASR-Streaming-7B@60d858b518b4e19d404af3737f848fc185b30177`.
It retains decoder state across 2.933 s chunks with 0.533 s lookahead, and
resets the two convolution encoders per window as the original does. It has
no fine word timestamps; reported timing is explicitly `chunk_bounds`.

The native live API, CLI, WebSocket and full HTTP paths have actual GPU
receipts. A short two-chunk check retained the original lexical output with
punctuation/case differences and achieved processing RTF 0.298, excluding
model load. Its first WebSocket delta was silence, not a measured first spoken
word. This short check does not qualify whole-call speaker attribution.

On the frozen 300 s, four-speaker overlap fixture without resets or a speaker
count oracle, native Streaming-7B completed all 103 chunks in 183.39 s cold
wall time, but assigned 131/132 speech rows to speaker 0. DER was
81.40% / 80.62% and cpWER 114.65%. The original Torch SDPA implementation
reproduced the collapse: DER 83.10% / 82.64%, cpWER 115.49%. Streaming remains
available for experimental live use and is unqualified for four-speaker call
publication. Fine timestamps or corrected identities are not inferred from
these outputs. See [the full pilot](../tools/diarization-bench/vibevoice-streaming-full-pilot.md).

## Call and publication contracts

The post-call client sends the finished mixed recording once, in English.
It retains every aligned word, overlap, anonymous speaker label, native rich
event and complete raw decoder response. It does not derive participant
identities from microphone channels or select a winning transcript without
reference evidence. NVIDIA uses aligned words; offline Microsoft uses native
utterances. Neither path invents missing word times.

The output budget is model-aware: offline Microsoft receives room for its
structured JSON records. Output-budget exhaustion, malformed JSON, duplicate
keys, non-finite times, reversed bounds, point speech, missing lexical labels,
incomplete alignment and missing actual GPU proof cannot silently become a
qualified publication. Known instantaneous nonlexical events retain their
native points; they are not widened into speech activity.

When both optional routes are enabled and their configured client revisions
are installed, the existing client can retain two independent candidates:

```sh
call-diarize-remote "$CALL_DIRECTORY" --asr-backend gufo \
  --asr-model nemotron-3.5-transcribe --gufo-output-dir comparison/nvidia
call-diarize-remote "$CALL_DIRECTORY" --asr-backend gufo \
  --asr-model vibevoice-asr --gufo-output-dir comparison/microsoft
```

Run the commands sequentially. The existing supervisor swaps models, and each
candidate retains its own raw response, transcript and revision without
overwriting the canonical transcript. No automatic output selector is added.

The publisher verifies the current recording hash and size, rendered Markdown
hashes and a digest over complete structured text, activity, words and raw
model text. Candidate runs retain evidence but never publish. A Microsoft
model selection must use that profile's configured revision rather than the
NVIDIA default revision.

The route uses the existing demand-loaded llama-swap supervisor. A guarded
native v240 multipart-lifecycle patch releases upload spill files after the
handler returns; upstream checks and eleven real-proxy lifecycle tests pass.
The actual packaged proxy qualification left no temporary upload files.
No cleanup service, extra model server or retry controller is introduced.

Native model installation follows Granite's directory-snapshot profiles and
`models.lock.json`. The public SDK and dependency identities are checked.
Replacing a compiled builtin with an identically named module was found to
bind changed private functions to the old executable; iterative module tests
therefore use a native empty host with its matching SDK. The integrated Nix
binary is qualified separately. More donor details are in
[native-reuse-map.md](../tools/diarization-bench/native-reuse-map.md), and fixture
hashes/scoring are in [diarization-fixtures-scoring.md](diarization-fixtures-scoring.md).
