# Frozen English fixtures and scoring

This bounded pilot compares speaker activity on one public AMI test meeting,
ES2004a. It is a smoke comparison, not a population-wide ranking. Input bytes,
manual annotation version, reference-repository revision and SHA256 hashes are
in [fixtures.json](../tools/diarization-bench/fixtures.json). No user recordings
are needed. AMI audio is CC-BY-4.0; the reference setup is Apache-2.0. Attribute
the AMI corpus and [reference setup](https://github.com/pyannote/AMI-diarization-setup).

| Fixture | Source interval, seconds | Purpose |
| --- | --- | --- |
| `ami-es2004a-start` | [0, 300) | Three speakers, quieter startup |
| `ami-es2004a-overlap` | [300, 600) | Four speakers, 47.31 seconds overlapping speech |
| `ami-es2004a-whole` | [0, 1049.3546875) | Fourth speaker arrives at 316.65s; identity continuity |

These intervals were selected from reference annotations before model outputs.
They overlap, so never pool their scores as independent recordings. Canonical
audio is the original mixed-headset, mono 16kHz PCM16. Preparation does not mix
isolated speaker channels or reveal speaker counts to inference. Crop times
are rebased to zero. A lexical word crossing a crop edge belongs by its
midpoint; its manual time interval is then clipped. Punctuation-only tokens
and non-lexical vocal sounds are excluded, matching the words-only DER task.
Lowercase English alphanumeric tokens and internal apostrophes are retained
for both reference and hypothesis. Truncated lexical words remain included.

Prepare on compute, using the isolated runtime, after staging this directory:

```sh
fleet-exec strix-coordinator --cwd /tmp/gufo-diarization-bench/dotfiles/tools/diarization-bench -- /home/tom/.local/bin/runtime-test -- python3 prepare.py --data-dir /tmp/gufo-diarization-bench/fixtures
```

Downloads and fixtures are outside Git. Every source hash is checked; existing
receipts and references cannot be replaced with different bytes. Per-fixture
`reference.json` records WAV geometry, input hash, source offset, word and
diarization boundaries. Speech activity uses seconds and nonempty half-open
intervals `[start,end)`. Aligned words may also have native point timestamps
(`start == end`); those points are counted and retained without inventing a
duration. They participate in cpWER and in the pinned MeetEval tcpWER metric.

The adapter contract is JSON with `schema_version: 1`, `fixture_id`, `model`,
`audio_duration`, `covered_until`, `status` (`complete`, `partial`, `failed`),
`timing_kind` (`native`, `chunk_bounds`, `forced_alignment`), and `segments`.
Each segment contains `start`, `end`, `speaker`, and optional `text`. Optional
`words` have those same fields with one timed lexical word. Set `produces_text`
for recognizers so an empty failed transcript is scored as deletions. Optional
`word_timing_kind` distinguishes aligned word times from diarizer boundaries.
The adapter's `runtime.audio_sha256`, when present, must match the reference.
`covered_until` means input processed, including silence, not last speech end.

Pinned dependencies are [requirements-scoring.txt](../tools/diarization-bench/requirements-scoring.txt):
`pyannote.metrics==4.3.0` and `meeteval==0.4.3`. Install and run these on compute;
MeetEval compiles native metric code and requires a C++ compiler. No model or
GPU is used for scoring. [The observed environment](../tools/diarization-bench/requirements-scoring.lock)
also freezes transitive versions for reproduction. With the compute scoring environment prepared:

```sh
fleet-exec strix-coordinator --cwd /tmp/gufo-diarization-bench/dotfiles/tools/diarization-bench -- /home/tom/.local/bin/runtime-test -- /tmp/gufo-diarization-bench/scoring-venv/bin/python -m unittest -v test_score
fleet-exec strix-coordinator --cwd /tmp/gufo-diarization-bench/dotfiles/tools/diarization-bench -- /home/tom/.local/bin/runtime-test -- /tmp/gufo-diarization-bench/scoring-venv/bin/python score.py --reference /tmp/gufo-diarization-bench/fixtures/ami-es2004a-overlap/reference.json --hypothesis /absolute/run/result.json --output /absolute/run/score.json
```

Primary DER includes overlap and has zero collar. Secondary DER excludes
**±250ms** around reference boundaries: pinned pyannote's `collar` parameter
is the full centered width, so the script passes **0.5 seconds**. Both widths
are recorded. DER components contain reference-speaker seconds, misses, false
alarms, confusion and correct time; rates are fractions, not percentages.
JER and automatic speaker-count error are also reported. One Hungarian
mapping covers the entire fixture. No local chunk relabeling or supplied
speaker-count correction is allowed; label drift remains an error.

The entire fixed scoring interval remains in use for partial/failed output.
Coverage and completion are reported separately; missing output is not
excluded. Native timestamp provenance is never assigned to VibeVoice streaming
chunk bounds. MeetEval computes whole-fixture cpWER when text exists and
tcpWER with a 5-second constraint only when genuine word times are provided.
Chunk-bound text can receive cpWER, but not a native word-timing score. cpWER
and tcpWER are secondary to the user's who/when priority. Their permutation
may differ from DER's because their objective is word error, not speaker time.

Scoring writes a new exclusive, read-only receipt containing reference,
hypothesis and scorer hashes plus metric versions. Raw adapter evidence stays
separate and is never edited by the scorer. Numeric acceptance targets have
not been invented: compare the fixed baseline before deciding whether a new
model improves the required behavior. No hardware winner follows from a
library test or a model-maker's published GPU throughput.

Metric behavior: [pyannote reference](https://pyannote.github.io/pyannote-metrics/reference.html#diarization),
[pinned collar implementation](https://github.com/pyannote/pyannote-metrics/blob/4.3.0/src/pyannote/metrics/utils.py),
[MeetEval interface](https://github.com/fgnt/meeteval/tree/v0.4.3).
