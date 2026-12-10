# NVIDIA post-call transcription through Gufo

The extension bundle is named `call-diarization`. It is being extended with
separate NVIDIA and Microsoft providers, following the multi-provider Granite
extension structure. All three native providers now compile in one package:
Nemotron 3.5, Microsoft offline ASR and Microsoft's separate Streaming-7B
checkpoint. The NVIDIA path has passed the packaged whole-call workflow;
Microsoft task-quality and live-audio GPU gates remain in progress. No
community release or system activation has happened.

The newer NVIDIA activity default applies the model maker's CallHome
hysteresis/padding to the probabilities already produced by Transcribe 3.5.
Actual packaged runs now score **21.47% / 13.74% DER** on the full ES2004a
meeting and **24.62% / 16.40%** on the independent IS1009a ten-minute holdout
(zero collar / ±250 ms, overlap included). Both components prove actual GPU
execution, and the complete client artifacts qualify without proxy upload
leaks. The initial comparison tables below retain the original native
0.5-threshold activity results for reproducibility.

These new `gufo-nix-callhome-*-r1` runs accidentally supplied the generic
business context twice through the benchmark's extra-hotwords argument.
Their raw receipts preserve that exact request. They establish the activity
and packaged contract checks; they are excluded from matched transcript
quality comparisons. Their 153.87/69.49-second request times also overlap
CPU conversion and compilation. A controlled rerun is required for a speed
comparison. This issue is in the finite benchmark invocation; the packaged
client's normal context appears once.

This implementation processes a finished English recording as a whole. It
keeps anonymous speaker activity, overlapping speech, aligned words and the
complete model text. It does not derive participant identities from microphone
channels. Incremental output and live audio capabilities are qualified separately for each model.

The provider runs NVIDIA's native C SDK **inside Gufo**, using Vulkan on Strix
Halo. It does not launch a Python worker or proxy inference to another server.
It is not a port of the model into Gufo's HIP kernels. Both the encoder and
decoder must prove actual GPU execution; a configured device name alone is
insufficient. Tokenization, resampling and alignment bookkeeping remain CPU
work. The core text model and its package are unchanged.

## Model and engine selection

The pinned model is [NVIDIA Nemotron 3.5 Transcribe 30B-A4B GGUF](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B-GGUF),
revision `6a0b4021f8a4d09d2cbc48ef27193564b0c21510`: **IQ4_NL decoder and
matching F16 encoder**. Its bundle is about 22 GB. It follows the official
Vulkan recommendation rather than assuming that the FP8 checkpoint's CUDA
runtime works on AMD. The exact files, sizes, license and hashes are in
[the catalog](../lib/nemotron-speech-models.json).

The engine is [NeMo-Speech.cpp 0.3.1](https://github.com/NVIDIA/NeMo-Speech.cpp/tree/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8),
with llama.cpp pinned to `bd4f514db14d87fded667787a7a963bfbaa98e89`.
The local SDK patch exposes already computed speaker/word/completion results,
cancellation and strict execution evidence. It deliberately uses **C ABI and
SONAME 3**, checked before calling structure-returning factories; it is not
binary compatible with upstream ABI 2.

This Vulkan path has **speculation disabled**. The official MTP and DFlash2
paths require the patched CUDA implementation. Transcribe's DFlash2 model is
a separate artifact; the Bolt LiLiCorr draft is not interchangeable. No draft
was downloaded or advertised as working on this backend.

Transcribe 3.5 already contains a parallel speaker expert and CTC alignment.
Its integrated speaker activity is different from the standalone
`nvidia/Nemotron-3-Diarization` model. The pinned native engine explicitly
rejects adding a separate diarization model to SALM. A standalone diarizer
comparison does not establish a supported combined pipeline.

## Initial matched comparison

The frozen public AMI fixture and scoring protocol are documented in
[diarization-fixtures-scoring.md](diarization-fixtures-scoring.md). The primary
excerpt is source seconds 300–600 of ES2004a: five minutes, four speakers and
47.31 seconds of overlapping speech. No speaker count is supplied to either
model, and one speaker permutation covers the whole excerpt.

| Five-minute overlap excerpt | NVIDIA IQ4_NL/F16 | Microsoft offline BF16 |
| --- | ---: | ---: |
| Inferred speakers | 4 | 4 |
| DER, zero collar, overlap included | 33.33% | 35.13% |
| DER, ±250 ms collar, overlap included | 32.22% | 25.90% |
| Speaker-attributed cpWER | 17.61% | 21.13% |
| tcpWER, 5-second constraint | 20.00% | Not available: no word times |
| One process, including model load | 32.05 s through Gufo | 248.78 s |

The Microsoft reference is `microsoft/VibeVoice-ASR-HF`, pinned at
`f22241c2062b3b25272bf117397e03d73381037a`. This is the native Transformers
conversion of the offline model, distinct from the installed September
Streaming-7B checkpoint. Explicit nonlexical events (`[Silence]`,
`[Environmental Sounds]`, `[Human Sounds]`, `[Music]`) can omit a speaker ID.
These events and all speech remain in the evidence; only speech enters this
words-only comparison. Unknown bracketed text is not silently discarded.

Gufo CLI and HTTP preserve the NVIDIA reference's activity and word timelines
on this excerpt, with identical scores. All 686 NVIDIA decoded words survive
alignment; all 610 Microsoft speech words survive normalization. NVIDIA's
diarization errors here are predominantly missed activity, rather than
incorrect speaker identity. The collar changes the ranking, so these results
do **not** establish strictly superior diarization.

The whole 1,049.35-second meeting produced four speakers, 553 activity
intervals and 2,558 aligned words: DER 27.24% at zero collar, 24.98% at ±250 ms,
cpWER 11.27%, and tcpWER 13.80%. The model HTTP request took 76.70 seconds,
after 8.44 seconds to become ready. The original client rejected two native
point timestamps; the model-output score is preserved separately from that
failed publication attempt. The corrected client retains these exact points
and reports them explicitly.

| Whole 17.5-minute meeting | NVIDIA IQ4_NL/F16 | Microsoft offline BF16 |
| --- | ---: | ---: |
| Inferred speakers | 4 | 4 |
| DER, zero collar | 27.24% | 28.32% |
| DER, ±250 ms collar | 24.98% | 18.06% |
| Speaker-attributed cpWER | 11.27% | 19.07% |
| tcpWER, 5-second constraint | 13.80% | Not available |
| One process including startup | 85.36 s | 800.73 s |

Microsoft finished with EOS and valid structured JSON. A separately hashed
normalization receipt recognizes its 27 nonlexical events without changing
any speech boundaries or words. Original model output and earlier parser
failures remain preserved. The whole-meeting result repeats the tradeoff:
NVIDIA is faster and makes fewer attributed word errors, while Microsoft
scores better with boundary tolerance. Neither wins every diarization metric.

This compares NVIDIA IQ4_NL/F16 against Microsoft BF16. It does not measure
Nemotron's quantization loss. Matched BF16 and Q8 controls are being prepared
from the exact official source checkpoint, keeping the F16 encoder fixed.

The first reference CLI process took 82.55 seconds before Gufo's later runs.
Shader and file caches differ, so 82.55 versus 32.05 seconds is not an engine
optimization speedup claim. Likewise, these are single-run task latencies,
not repeated warm-model distributions. The HTTP excerpt used about 22.29 GB
peak GTT and 0.49 GB VRAM; these are sampled whole-device counters under the
shared lock, not process-attributed allocations.

The comparison above is one public meeting. Its crops overlap and must not be pooled as
independent samples. Published model-maker benchmarks use other protocols
and hardware; they do not replace these local measurements.

The separate Nemotron 3 diarizer scored 33.28% DER on the overlap excerpt and
26.90% on the full meeting, versus 33.33% and 27.24% for the integrated branch.
The dedicated model needed about 1.04 GB peak device GTT and 7.39 seconds for
the whole meeting, including startup; it produces no transcript. These
activity scores alone do not qualify a combined speaker-attributed transcript. The
overlap diagnostic used the exact recorded adapter without a controlled seed;
the whole diagnostic records seed 42. Neither has a speaker-count oracle.

Packaged qualification then completed the whole meeting through the real
llama-swap proxy, using the call client's configured Gufo backend, pinned
revision, English context and canonical publication defaults. It retained
553 activity intervals, 2,560 words, both native point timestamps and the
original decoder speaker tags; schema 2 was qualified with verified GPU
execution for both components. The request took 93.92 seconds including
demand loading. Diarization was unchanged; cpWER was 11.12% and tcpWER 13.76%
with the generic business-call context. The matched model-comparison tables
above retain their original empty-context NVIDIA results.

That qualification uses Gufo package `j1wqc8pbx385kc95iqgchg8lnvnliik8`,
SDK ABI 3 package `w00w11mw87i4qvr6cadgddjsxr9dycbv`, and the strict decoder
fallback quarantine. Its receipt is `gufo-nix-proxy-whole-r2/receipt.json`.
The unpatched v240 proxy retained a 33,579,394-byte multipart temporary file
after the request. The NVIDIA module therefore selects a version-guarded
native proxy patch: capture the parsed form before downstream request
rewriting and remove its temporary files when the complete handler returns.
Upstream Go checks and eleven real-proxy lifecycle tests pass, including
large-upload byte preservation, rewriting, errors and cancellation. The
patch does not alter model inference or introduce a cleanup service.
The patched-proxy rerun, `gufo-nix-proxy-whole-r3/receipt.json`, qualified
the same complete recording in 86.68 seconds including demand loading
(87.02 seconds for the whole test), with no multipart temporary files left
after the request. The Gufo, SDK and client packages were unchanged.

## Integration and qualification

[The native extension](../pkgs/gufo-extensions/call-diarization) is compiled
into a separate Gufo package. The existing pinned Gufo input is reused, with
typed speaker/timestamp API additions. The speech package disables both HIP
and the unused NPU runtime; the SDK supplies the actual Vulkan GPU execution.
It uses no resident helper, downloader, retry controller or speculative draft.

The configuration is opt-in until qualification:

```nix
services.gufo-nemotron-speech = {
  enable = true;
  useForCalls = true;
};
```

The route is `nemotron-3.5-transcribe` on the existing Gufo endpoint at port
8731. It starts only on demand through llama-swap, shares the existing single
backend group, and unloads after 120 idle seconds. The audited proxy v240
keeps active requests alive across TTL expiry and waits for them before a
normal model switch. Its response-header timeout is 3,600 seconds. The client
timeout also includes queuing and model startup; neither creates a hard queue
latency guarantee.

The native server uses context 73,728, a 512 MiB request-body cap, and a
provider-specific one-hour audio limit. Existing providers retain their
30-minute limit. One hour of mono 48 kHz PCM16 fits the HTTP cap; compressed
inputs can also be decoded. The CLI's existing 256 MiB input-file limit is
unchanged. Calls longer than one hour are rejected rather than silently cut.
The one-hour limit is a configured capacity; the longest completed inference
measurement so far is 17.5 minutes.
The call client sends a duration-derived output budget of
`ceil(6 * seconds) + 24`, capped at 65,536 tokens, and requests English.

Enabling the route declares the bundle in the wanted set. Nix activation and
server startup move no weights. Acquisition uses NAS `library-fetch`, followed
by an explicit native `local-models-borrow` transaction on compute. There is
no startup download. Keep the existing Microsoft loan until comparison and
cutover are complete; no blanket pruning is part of this work.

Manual call processing accepts `call-diarize CALL --asr-backend gufo` with
an endpoint and configured package/checkpoint revision. Its manual default is
`CALL/gufo-candidate`; an explicit output directory overrides configured
publication. The module's `useForCalls` selects Gufo and canonical publication
for the ordinary post-call worker. Gufo dispatch bypasses Torch setup.

Raw HTTP bytes, request/source identities, execution evidence, alignment and
completion status remain immutable. `raw_model_text` preserves native SALM
response text including decoder speaker tags; the upstream SDK trims its
surrounding whitespace. Canonical publication requires complete alignment,
verified GPU execution for both components, the configured revision identity,
and genuine raw decoder text when lexical output exists. Complete zero lexical
output is represented explicitly. Anonymous acoustic slots are not assumed to be the same
namespace as decoder `<spk:N>` tags. Point timestamps are retained as points;
reversed bounds and empty activity intervals are invalid.

The publisher verifies the current recording hash and size, rendered Markdown
hashes, and a deterministic digest of the complete structured text, activity,
words and raw decoder text. Candidate output is not selected for publication.
Remote explicit candidate directories return evidence without publication,
including successful candidates; exit status 2 remains nonzero. Compute
scratch remains when processing or return fails.

CPU tests cover ABI mismatch before factory calls, option forwarding,
cancellation, overlapping timelines, partial results, actual token usage,
audio-duration boundaries, publication tampering and remote evidence return.
Actual GPU output, full-call HTTP completion and the final Nix-built binary
must also pass before declaring the deployed path qualified.
