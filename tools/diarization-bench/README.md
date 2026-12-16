# Post-call diarization comparison

Reference benchmarks and integration checks for native call transcription with
speakers on Strix Halo. They were written for the bundle that preceded the two
published extensions; paths and revisions in the receipts are those of that
time. Tom's expanded 2026-12-10 direction includes NVIDIA
Nemotron 3.5 Transcribe and Microsoft VibeVoice-ASR, plus feasible live audio
through the separate Streaming-7B checkpoint. Post-call diarization quality is
central. Functional live support and four-speaker quality have separate gates.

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
- Microsoft offline ASR: official Transformers conversion
  `microsoft/VibeVoice-ASR-HF`. This adapts the offline model; it is not a
  newly trained September streaming checkpoint. Its generated native
  speaker/start/end/content output is the original offline reference for the
  native HIP implementation. Explicit encoder-mean and attention controls
  distinguish actual SDPA/Flash dispatch from eager arithmetic.
- Existing Microsoft Streaming-7B: original and native live implementations,
  also run unpaced on the common recording. Its chunk bounds must stay labelled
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

Keep output validity, task scores and publication qualification separate.
A valid complete native response can still require review for unattributed
speech. Preserve such a row as an explicitly unassigned stream when scoring;
check that the optimal metric mapping does not give it a reference identity.
Do not silently remove it or widen the frozen nonlexical-event whitelist.
