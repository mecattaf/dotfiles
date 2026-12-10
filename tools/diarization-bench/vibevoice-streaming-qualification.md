The native Streaming7B path passed a bounded two-chunk functional and
performance check on Strix Halo. This establishes retained decoder state,
real incremental API routing and short-clip processing capacity. It does not
establish long-session diarization accuracy or identical numerical decoding.

The tested source is commit `9a0418de85a0f69b0bd6fe83d762bc3b3cb96bb2`;
the packaged binary is
`/nix/store/mfsjm17y6wlai1znrbn6cbyh2axgys10-gufo-call-diarization-0-unstable-06aea4c-call-diarization-bd345c0944bc-nonpu-f0f2d9fb9e3d`.
It uses the original Microsoft source
`1541f590c7099820f10ea012f48d2399282df69f` and checkpoint
`60d858b518b4e19d404af3737f848fc185b30177`.

The public fixture starts at AMI ES2004a second 310: exactly 140800 mono24k
PCM16 samples, or 5.8667 seconds. Its SHA-256 is
`38268e801bc880e376245f0d5a8f5e848801aad372a2a7d85c996ba5d9edbc62`.
The source hash, exact FFmpeg argv, sample counts and resampling version are
retained in `streaming-fixtures/ami-es2004a-speech-310s-r1/source.json` on
compute. No amplitude normalization was added.

Each logical chunk has 22 frames and four lookahead frames, with hop3200.
Both convolutional encoders reset for each overlapping window, matching the
original short-window path; the Qwen KV state persists. The original Gaussian
sampler draws a fresh signed scalar with scale `fix_std/.8=.625` for every
window, multiplied by independent per-latent normals. The native counter
advances by 1665 per window. This preserves that scale-mixture distribution;
the native and Torch PRNG streams are not asserted bit-identical. Matched
noise was captured before the final BF16 addition for component comparison.

CPU qualification passed two-chunk overlap/tail handling, one prompt per
session, continuous noise counters, cancellation/failure guards, global output
budgets, source-split-invariant resampling and split speaker-tag preservation.
Every required alias, shape and BF16 dtype was checked against the real
checkpoint headers. Native and original tokenizer prompts match all 31 IDs
and the speech-start/end, chunk-end and EOS IDs.

The packaged GPU results were:

| Check | Observation |
|---|---|
| Original two-chunk oracle | 6.03s load, 2.90s inference |
| Native matched-noise replay | Exact KV lengths 31 → 64 → 105; both native chunk-end stops |
| Native public live API | Two incremental chunks, original speaker text and genuine selected-terminal raw evidence |
| Native `transcribe --live --format json` | 1.745s processing / 5.867s audio, RTF0.298; slowest packet0.747s, Finish0.998s |
| Paced WebSocket | First delta4.344s after playback start; completion7.043s; native server confirms `live=true` |
| Same native server HTTP | 2.018s; identical text; both HIP execution proofs true; `chunk_bounds`; original source unchanged |

The native CLI's processing timer excludes model loading and initial prompt
prefill. Its result uses the existing `gufo.live-transcription.v1` schema;
no alternate runtime or timing wrapper was added. The WebSocket test uses
the native English/empty-prompt live-selection conditions and 100ms packets,
then checks the regular verbose JSON route on the same loaded model. The
owned ephemeral server shuts down normally and leaves no service enabled.

The first chunk was `[Silence]`; speech arrived in the second chunk at Finish.
Thus the precommit event proves incremental routing, but does not measure
first-spoken-word latency. The original and native matched-noise replay keep
the same lexical words in the short speech passage, with punctuation/case
differences. Encoder relative L2 differences range from0.5% to2.1%, and
projected-feature differences are0.84% and1.07%. No exact numerical parity or
speaker-accuracy conclusion follows from this clip.

Streaming output carries model-generated anonymous speaker tags. Its time
ranges are input chunk bounds, with no forced word alignment or invented
speech boundaries. Raw output preserves actually selected stop tokens; a
budget-injected chunk-end is never presented as generated output. No automatic
five-minute reset or speaker stitching is introduced.

Compute evidence is under `runs/vibevoice-streaming-{official-2chunk,native-replay,native-live,websocket}-r1/`
and the adjacent GPU memory receipts. CPU logs and checksum-preserved copies
are under `/tmp/gufo-vibevoice-research/streaming-results-9a-r1` on NAS. The
reference helper is `vibevoice_streaming_golden.py`; the HTTP/WebSocket client
check is `vibevoice_streaming_live_check.py`, which imports no model code.
