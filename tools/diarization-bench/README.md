# Post-call diarization comparison

Reference benchmarks and integration checks for NVIDIA Nemotron 3.5 Transcribe on Strix Halo. Tom's
2026-12-10 direction is post-call diarization and transcription; live streaming
is outside the delivery scope. NVIDIA is the implementation target. Microsoft
is the comparison, not a second optimization project.

The original GPU check time was 2026-12-10 03:50:37 UTC. Tom explicitly allowed
an earlier check at 02:05 UTC after the SVG progress update. Reference jobs now
use the existing shared SVG lock on compute. Never interrupt another session
or change its lock path. CPU preparation continues independently.

## Common evidence

[Fixture and scoring instructions](../../docs/diarization-fixtures-scoring.md)
define checksum-pinned public English AMI inputs. The primary five-minute
fixture is `ami-es2004a-overlap`, source seconds 300–600, with four speakers
and overlapping speech. Whole-recording validation adds late speaker arrival
and identity continuity. These overlapping crops are not independent samples.

The scorer's structural checks and reference self-check validate the metric
pipeline. Actual retained inference results, their limits, and the packaged
Gufo qualification are described in [the integration report](../../docs/nemotron-call-transcription.md).
The structural self-checks are separate from those measurements.

## Models and runtimes

- NVIDIA 3.5 Transcribe: pinned official NeMo-Speech.cpp, initially its
  documented Vulkan IQ4_NL decoder and F16 encoder. Preserve the native
  speaker-branch timeline as well as aligned transcript words. Record
  alignment failures and incomplete output.
- Microsoft offline ASR: official native Transformers conversion
  `microsoft/VibeVoice-ASR-HF`. This adapts the offline model; it is not a
  newly trained September streaming checkpoint. Its generated native
  speaker/start/end/content output is the matched offline comparison.
- Existing Microsoft Streaming-7B: optional deployed-baseline diagnostic,
  run unpaced on a bounded recording. Its chunk bounds must stay labelled
  approximate; they are not native diarization timestamps.
- Nemotron 3 standalone diarizer: optional diagnostic for speaker activity,
  distinct from the complete 3.5 transcription workload.

`model-lock.json` uses the existing NAS `library-fetch` scoped-manifest format.
It pins source revisions, file sizes and SHA256 hashes. Acquisition happens
through that tool on NAS, followed by explicit staging to compute. Downloads
and run outputs are outside this checkout; model weights are never committed.

Keep precision and decoding identities explicit. The initial Vulkan path has
no speculative decoding. Native Gufo MTP/DFlash qualification is separate, and
the Transcribe drafter is not interchangeable with Bolt's LiLiCorr drafter.

## Preparation locations

The NAS worktree is `/tmp/gufo-diarization-bench/dotfiles`. Stage non-secret
source exports and inputs under `/tmp/gufo-diarization-bench` on
`strix-coordinator`; do not clone dotfiles there. Use `fleet-exec` for heavy
commands and the target's `runtime-test` for runtime-sensitive tests. Read the
repository and session instructions before running build or GPU commands.

Keep exact argv, revisions, artifact hashes, raw outputs, adapter versions,
completion status, loading time, inference time, memory and scoring receipts.
Report which measurements include startup. A second process reading cached
weights is not a resident-model warm inference measurement.
