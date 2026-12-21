The SDK patch targets NVIDIA/NeMo-Speech.cpp commit
`abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8` and its unchanged llama.cpp
submodule `bd4f514db14d87fded667787a7a963bfbaa98e89`. It is independent of
the reference CLI serialization patch. The production Nix recipe, now in the
call-diarization extension repository with this same patch, applies it to
declared pinned source dependencies; compilation performs no downloads.

The missing public contracts are concrete: expose the native speaker activity
and overlap-retimed word streams already computed by SALM; expose alignment,
unaligned-word and actual end-of-turn completion evidence; forward an explicit
output cap, instruction and cancellation callbacks; configure the existing
context and batching limits; and verify actual neural GPU placement.

The patched C SDK is ABI 3, with `libnemo_speech_asr_c.so.3` and an explicit
`nemo_speech_asr_sdk_abi_version()` check before Gufo calls a default factory.
Matching headers and library are required. The upstream default factories
return structures by value, so growing their return types breaks binary ABI
even when size-tagged input prefixes are checked correctly. No claim of
binary compatibility with upstream SONAME 2 is made.

Positive `max_output_tokens` caps the runtime's existing duration-derived
budget; zero preserves that native policy. `generation_complete` records
the actual native `end_of_turn` flag, independently of alignment success.
The existing cancellation predicate reaches the native queue/decoder, whose
cancelled exception maps to the C CANCELLED status. A false text callback
sets that same cancellation predicate. No client-side timeout pretends to
cancel native work.

Strict GPU verification is opt-in in the SDK and mandatory in the Gufo
provider. Encoder sessions inspect actual GGML scheduler assignments before
arithmetic runs, including cached direct GPU graphs. Decoder evaluation
callbacks inspect the scheduled output tensor's actual buffer device and
reject CPU or host-buffer arithmetic; token embedding lookup is explicitly
placed on the GPU. Native CPU fallback fails the request. Verified evidence
is emitted only after checked graph work has executed. Tokenization,
resampling and CTC alignment bookkeeping remain CPU preprocessing and
postprocessing, outside the neural execution claim.

Strict decoder fallback is a terminal error for that loaded engine. The pinned
CPU backend polls `llama_context_params.abort_callback` after each operation
and propagates `GGML_STATUS_ABORTED`; it can finish the observed CPU operation
before stopping. Vulkan provides no corresponding abort hook. Evaluation
boundaries therefore also check the sticky fallback flag immediately before
and after every decode/prepare/launch, before partial outputs are consumed.
Speculative processing boundaries receive the same check. Subsequent requests
fail before encoding or recurrent/KV state work, with an explicit quarantine
and unload/reload-required error. The flag is never reset on a possibly
corrupted engine. No retry or model fallback is introduced. Successful GPU
arithmetic, sampling, prompts, quantization and non-strict behavior are unchanged.

The CPU GGML scheduler test exercises the actual native abort hook, verifies
that a nominal scheduler success without that hook still cannot expose partial
outputs, checks that a quarantined engine never enters its next evaluation,
and checks unchanged non-strict computation. It links only GGML CPU/base,
initializes only the CPU backend and uses no model or GPU. The SDK's Nix
installed-package check builds and runs this test alongside its public CMake
consumer compile/link check.

The diagnostic additions retain the encoder's genuine frame-major `activity10`
probabilities in the result and expose an encoder-only recognition operation.
That operation reuses SALM's existing diarization-only queue path, forwards
native cancellation, and reports only encoder execution evidence: it never
inherits a decoder proof from warmup or an earlier request. It generates no
text. Regular transcription also retains these probabilities, without changing
its decoding or native activity intervals.

Standalone diarization now accepts an append-only `require_gpu_compute` flag.
When enabled, it uses the same actual pre-arithmetic scheduler checks as the
encoder, including cached graphs. A finished, successful job with checked
neural work can expose verified execution; failed, unfinished and empty jobs
cannot. The backend/device strings alone are configuration, not proof. The
node counter is a model-wide monotonic counter: its delta is diagnostic and
can include concurrent streams on that model, rather than an exact per-job
operation count. The strict check applies to every neural graph regardless.
Legacy non-strict standalone execution and its resource lifetime are preserved.

The pure C `nemo_speech_diar_postprocess_f32` entry point applies the existing
native segment postprocessor to retained probabilities, without loading a
model. It preserves overlap and the original CallHome defaults; it does not
assign words or speaker identities. Its two-call output contract validates
finite probability values, geometry and buffer capacity before writing. The
installed-package CPU test checks overlap, unchanged probability bytes, invalid
shape/NaN/buffer rejection, missing GPU proof and strict CPU refusal. No model
or GPU initialization is needed for those checks. These additions remain part
of the unreleased matching-header/library ABI3 package.

CPU preparation completed on strix-coordinator through runtime-test:

- Patched Vulkan SDK built and installed under
  `/tmp/gufo-diarization-bench/nemo-sdk`, independently of the unchanged
  reference build under `build/vulkan-asr`.
- Gufo v0.41.0 plus API 0.3.77 and the native extension built together under
  `/tmp/gufo-diarization-bench/gufo-contract/build/nemotron-sdk`.
- The fake C ABI test passed option forwarding, identity-slot consistency,
  native activity and aligned word overlap, explicit partial completion,
  failed execution evidence, invalid bounds/input and cancellation checks.
- The Gufo version command reports the provider available without HIP.

This document records CPU preparation. Actual GPU execution, numerical
comparison and call publication are recorded separately in
`docs/nemotron-call-transcription.md`; CPU compilation and fake ABI tests do
not establish those claims. Cancellation plumbing is tested, while measured
real-request cancellation latency remains a separate qualification.
