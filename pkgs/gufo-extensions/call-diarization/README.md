# Call diarization

This bundle presents separate NVIDIA and Microsoft ASR providers. Each runs
inside Gufo. The Microsoft implementation reuses Gufo's native HIP primitives
and tokenizer; it reads the original BF16 safetensors without a Python runtime.

| Provider | Checkpoint | Output | Qualification |
| --- | --- | --- | --- |
| `nemotron-transcribe` | Nemotron 3.5 Transcribe | Overlapping speaker activity, transcript and aligned word times | Packaged whole recording and independent heldout qualify |
| `vibevoice-asr` | VibeVoice-ASR-HF | Native timestamped utterances, speaker labels and rich events | Five-minute overlap producer passes; valid whole/heldout outputs each retain an unattributed speech segment for review |
| `vibevoice-asr-streaming` | VibeVoice-ASR-Streaming-7B | Incremental audio and speaker-tagged text with chunk bounds | Live API/CLI/WebSocket/HTTP work; four-speaker diarization fails in both native and original implementations |

Only qualified profiles belong in production routes. The two Microsoft
checkpoints have different tensor keys, prompts, sampling and session state;
the streaming checkpoint does not provide fine word timestamps. Complete raw
outputs remain available when comparing the vendors. Disagreement alone does
not establish which model is correct.

## Native model installation

The three model profiles follow Granite's directory-snapshot approach. Gufo's
native installer checks every locked file's size and SHA-256 and reuses a
matching Hugging Face cache. Install only the profiles you want:

```sh
gufo model install nemotron-3.5-transcribe
gufo model verify nemotron-3.5-transcribe
gufo model install vibevoice-asr
gufo model verify vibevoice-asr
gufo model install vibevoice-asr-streaming-7b
gufo model verify vibevoice-asr-streaming-7b
```

The NVIDIA pair is about 22 GB; each Microsoft snapshot is about 17 GB.
`models.lock.json` pins the original revisions and complete tokenizer/config
files. Weights are not included in the extension. Existing verified local
snapshot directories also work with `--model`.

For offline Microsoft, the measured five-minute configuration is:

```sh
gufo serve asr --model vibevoice-asr --context 32768 \
  --vibevoice-attention-mode aotriton --vibevoice-noise-mode mean
```

`mean` is the original model's explicit deterministic encoder control;
`sample` retains its stochastic features. Native seeds and Torch seeds do not
identify identical random draws. AOTriton uses native FlashAttention, adapted
from Tom's Granite extension with its original Apache-2.0 notice. No Torch or
Python inference runtime is needed. Eager and FP32 math attention are explicit
comparison modes; matching the reference's actual attention dispatch matters
for task quality. A larger context permits longer input/output budgets but is
not itself an hour-long quality measurement.

The separate Streaming-7B checkpoint supports `gufo transcribe --live --format
json` and the existing ASR live WebSocket path. Its chunk bounds are coarse;
its four-speaker quality is unqualified. It is not a substitute for the
offline model's native utterance timestamps.

## Optional offline DFlash2

The compatible original BF16 drafter can be installed with Gufo's native
optional-component command:

```sh
gufo model install vibevoice-asr --component draft
gufo model verify vibevoice-asr
```

Installation prints the absolute `--vibevoice-draft` sidecar path. Pass that
path explicitly when serving or transcribing; this pinned Gufo resolves model
IDs only for `--model`, so a bare model ID is not a draft path. The optional
file is `model.safetensors`, which does not collide with the target's eight
shards or replace its configuration. The loader validates all 82 draft
tensors, vocabulary, shapes and original BF16/I32 types.

```sh
gufo serve asr --model vibevoice-asr --context 73728 \
  --vibevoice-noise-mode mean \
  --vibevoice-draft /absolute/path/printed/by/the/installer/model.safetensors
```

Drafting requires AOTriton attention, the offline default. Empty or `off`
disables the draft. Every emitted token comes from full-vocabulary target
verification, retaining ordinary single-query arithmetic and exact accepted
cache frontiers. The draft's reduced vocabulary cannot suppress the target's
actual EOS.

On the frozen five-minute mean-mode input, all 2,596 generated IDs including
EOS are identical to plain decoding. Generation took 183.89 s plain versus
89.65 s drafted (2.05×); fresh diagnostic processes took 194.35 s and 107.00 s.
Those process measurements include the diagnostic workload and are not an
HTTP latency claim. Short and 75-second parity, B1/2/4/8 target-logit identity,
token budgets, cancellation/reset, context fallback and cache frontiers also
passed. The drafter remains optional; Streaming-7B uses no draft.

## NVIDIA execution contract

This Gufo ASR extension runs NVIDIA Nemotron 3.5 Transcribe inside the Gufo
process through the pinned NeMo-Speech.cpp 0.3.1 C SDK. It launches no Python,
HTTP server or child inference process. Its backend is Vulkan; the provider
declares `serving.hip=false` so Gufo does not open HIP for this route. This
integration does not claim a Gufo HIP decoder or DFlash acceleration.

The provider is `nemotron-transcribe`; its public model ID is
`nemotron-3.5-transcribe`. It requires Gufo extension API 0.3.78, including
the typed speaker/timestamp, incomplete-result and execution-provenance
contract in `tools/diarization-bench/gufo-segments.patch`. The installed SDK
must include `nvidia_sdk_details.patch` at the pinned NVIDIA commit. CMake
finds its declared dependency with `find_package(NeMoSpeech 0.3.1 EXACT
COMPONENTS ASR)`. No dependencies or weights are fetched during compilation.
The patched SDK has C ABI 3 and SONAME 3. Matching headers and library are
required because its default factories return structures by value; input
size tags do not make those return values binary compatible. The provider
checks the SDK ABI before entering a default factory. It cannot replace an
unpatched SONAME 2 library for existing clients.

The first reference artifact is NVIDIA's IQ4_NL decoder and matching F16
encoder from the exact revision and SHA-256 values in
`tools/diarization-bench/nvidia_selection.json`. The decoder's metadata names
its encoder; the native runtime verifies their checkpoint identity and the
presence of the CTC timing head. A model directory resolves the official
IQ4_NL filename. `--mmproj` supplies an explicit encoder override through
Gufo's public sidecar option when needed.

One loaded native model owns one decode slot. MTP and DFlash2 are disabled
because the official Vulkan path supports neither. Context capacity comes
from Gufo's `--context`; the post-call route uses 73,728 tokens, NVIDIA's
native SDK default for an hour. Its guard conservatively budgets 12.5 audio
tokens and six output tokens per second plus prompt overhead. The model card
advertises a 64K serving context and the decoder configuration allows a
larger position range; these are distinct from an hour-long qualification.
Only actual benchmark recordings establish tested duration and quality.
Audio longer than 3,600 seconds fails; the extension does not split it into
independent speaker contexts.

The request's `max_new_tokens` is an actual upper bound on the native decode,
capped at 65,536. An output stopped by that bound has `incomplete=true`.
Omitting a language keeps native automatic selection; an explicit language
is passed to the native prompt. Context terms extend the speaker-attributed
instruction. Cancellation reaches the native queue/decoder through its
existing cancellation check, and a rejected progress callback requests the
same cancellation. Native work already executing may finish its current
step before cancellation is acknowledged; the caller's samples stay alive
until the native request is released.

Segments come from the parallel speaker encoder's native 10 ms activity,
including simultaneous speakers. The default `--nemotron-speaker-segments
callhome` applies NeMo's frozen onset/offset hysteresis, duration filters and
padding to these genuine probabilities. `native` preserves the original
0.5-threshold intervals for comparison. This uses the existing 3.5 encoder;
it does not load an extra diarization model. Words are its overlap-retimed
CTC alignments. Both
use the native `speaker_slot` as `slot:N`, stable within a recording; inline
LLM speaker labels remain in `decoded`, exported in JSON as `raw_model_text`.
The plain transcript and acoustic slots remain separate. Unknown word identities remain
absent. Native segment times and forced-alignment word times carry separate
provenance. Alignment failure or unaligned words is explicit and marks the
result incomplete. Millisecond rounding at the final audio boundary is
clamped by at most one millisecond; larger invalid bounds fail.

The strict SDK option checks actual encoder graph scheduler assignments and
the decoder's scheduled tensor buffers. A CPU-assigned non-view operation
fails rather than qualifying through fallback. Token embeddings are placed
on the GPU in strict mode. Successful results carry measured encoder and
decoder device names only after checked graph work. Tokenization, audio
decoding/resampling and CTC alignment bookkeeping are CPU preprocessing or
postprocessing, outside the neural execution claim. A configured GPU number
alone never produces verified provenance.

The CPU test links a fake implementation of the same installed C ABI. It
checks actual option forwarding, overlapping activity and words, identity
slots, output-budget completion, partial alignment, unknown identity,
invalid audio/bounds, failed GPU evidence and callback cancellation. A real
GPU qualification is required before the provider is used to publish call
transcripts. Build/load timings are separate from transcription timings;
zero component timings are not measurements. See
`docs/nemotron-call-transcription.md` for the separately retained real GPU
and packaged call-workflow qualification; this CPU test is not its substitute.
