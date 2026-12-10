# Gufo timed ASR result patch

`gufo-segments.patch` applies to Gufo v0.41.0,
`06aea4c2a05a199eb053e10a14ec6ee4b858673f`. It was prepared in the isolated
`/tmp/gufo-diarization-bench/gufo-contract` worktree. Latest main
`324bd708088e3cd371aa7570e64a2fad8f0108dc` still lacks this result contract;
its additional live options do not supply timed segments. Neither the active
SVG checkout nor production services were changed.

The additive extension API record computes **0.3.78** on this release base.
It appends timed segment/word vectors with optional speaker labels and explicit
native/forced-alignment/chunk-bound provenance, completion/alignment status,
and optional per-component execution evidence. Providers set `sample_rate`
and `audio_samples` consistently with their timestamps. Unknown execution
proof remains omitted or unverified; selecting Vulkan is not GPU qualification.

`verbose_json` preserves overlapping activity and serializes word text under
`word`. It rejects non-finite, negative, reversed and out-of-duration bounds,
empty supplied speakers and missing timing provenance with HTTP 500
`invalid_transcription_result`. Optional words remain absent for text-only
providers. Existing HTTP `text`, `json`, SSE deltas and rejection of
`timestamp_granularities[]` remain intact. The SSE terminal
`transcript.text.done` event carries the same validated typed fields as verbose
JSON. Deltas remain provisional: invalid final metadata or a final prefix
revision emits an error without a successful done event. Terminal
`streaming_capabilities` distinguishes generated-text output from incremental
audio input; selected Nemotron 3.5 supports the former and not the latter. No standalone diarization registry
or live timed-callback contract is introduced.

CLI `gufo transcribe --format json` calls the same serializer, retains its
existing scalar fields/schema, and includes the timed fields, alignment status
and execution provenance. Its backend label comes from the provider. Invalid
typed results return exit 1 before any JSON is printed; text mode is unchanged.
CLI help describes native speech recognition without assuming HIP.
HTTP verbose JSON and CLI JSON also preserve the provider's existing non-empty
`decoded` string as optional `raw_model_text`, including decoder speaker markup.
The host neither derives it from plain `text` nor rewrites the structured speaker
or timestamp fields. Empty values are omitted; text remains unchanged. SSE
retains the raw value only in its successful final event.
This adds no result member or extension API version.
Providers with exact completion usage but no token IDs may set optional
`generated_token_count`. CLI JSON and HTTP logs prefer it over the token-ID
vector length; HTTP verbose JSON emits it when present. Unknown usage keeps
the existing fallback. No token IDs are fabricated.

`AsrRunner::MaximumNewTokens()` retains 512 by default; the HTTP handler reads
the provider's bound, retaining the 256 default. The NVIDIA provider may
override 65536 for explicit long-recording budgets. `BackendName()` retains
`native-hip` by default and lets the SDK provider report `nemo-sdk-vulkan`
truthfully. This header alone is not evidence of component execution.

`MaximumAudioSeconds()` returns a positive `uint64_t` duration, defaulting to
1800 seconds for existing providers. HTTP decoding uses that provider bound;
the SDK provider can declare 3600. The integral type excludes NaN/infinity,
and zero is rejected by service initialization and the decoder. This does not
raise request-body or CLI file-size byte limits: the existing CLI 256 MiB
guard remains, and a 48 kHz mono PCM16 hour needs the separately configured
512 MiB HTTP body limit.

CPU validation on strix-coordinator, 2026-12-10, through `runtime-test`:

- The registered `audio_asr_result_test` source compiled with GCC16.2/C++20,
  `-Wall -Wextra -Werror -UNDEBUG`, and passed. Cases cover native overlaps,
  optional speakers, unchanged empty providers, invalid provider output,
  transactional failure, partial alignment, provider capability defaults and
  unknown-versus-verified component execution.
- Modified HTTP and ASR service translation units passed syntax checks.
  The existing project's aggregate-initializer warning convention was kept
  with `-Wno-missing-field-initializers` for those checks.
- The repository format check passed all 1363 C++ files. Extension API inventory
  passed at 0.3.77 with 219 paths; source-layout and docs checks passed. The test target
  is registered in CMake/CTest and the hosted `check-pr` target list.
- Reverse-apply checking confirmed the packaged patch matches the worktree.
- The updated CLI and `gufo` binary rebuilt in the existing SDK build tree.
  CTest `transcribe_cli_test` and `audio_asr_result_test` both passed (0.01s
  total), including legacy text/JSON behavior, timed overlapping output,
  provenance/alignment fields and invalid-bound rejection with no partial JSON.
  The rebuilt CLI help shows the generic native description.
- After adding the optional usage count, both targets rebuilt and CTest passed
  again. Tests distinguish legacy counts from token IDs and SDK-style explicit
  counts with empty IDs. Extension API inventory remains 0.3.77.
- CTest `audio_buffer_test`, `transcribe_cli_test` and `audio_asr_result_test`
  passed together (0.15s). Complete mono PCM16 WAV buffers at 8 kHz test exact
  1800/3600-second acceptance, one-sample-over rejection, preserved legacy
  error text, zero-limit rejection and cancellation. This validates decoding
  capacity, not hour-long model inference. API inventory, source-layout and
  docs checks passed after the duration change.
- After adding `raw_model_text`, `transcribe_cli_test` and
  `audio_asr_result_test` rebuilt and passed (0.01s) in the native package's
  Nix environment with the final ABI3 SDK CMake prefix. They cover exact
  tagged/quoted UTF-8 raw content through CLI JSON, omission when empty,
  unchanged plain text, overlapping segments and zero-length point events.
  API inventory remains 0.3.77; docs and changed-file format checks passed.

- After adding SSE final metadata, `audio_asr_result_test` rebuilt and passed.
  Direct endpoint tests cover complete/partial terminal results, overlapping
  activity, native point words, raw decoder text and GPU evidence; invalid
  bounds and final prefix changes emit errors without success; a disconnected
  writer propagates cancellation. Incremental-audio capability remains false
  for the selected offline model.

Model HTTP/CLI inference remains a separate integration qualification. No GPU
execution, model download, dispatch proof or quality/speed improvement is
claimed by this patch.

`AsrRunner::InputSampleRate()` defaults to 16000 and accepts 8000–192000 Hz.
HTTP resamples the original upload directly to that rate. The default retains
`pcm16k`; other rates use lossless mono float32 WAV through existing `wav`.
CLI WAV remains untouched. CPU endpoint tests for JSON and SSE preserve an
actual 10 kHz sine from 48 kHz into 24 kHz, proving there is no intermediate
16 kHz decimation. Invalid declared rates fail initialization. CTest
`audio_asr_result_test` and `audio_buffer_test` passed together (0.21s).
