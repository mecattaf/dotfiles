# Full Streaming-7B pilot

This is an experimental whole-fixture task benchmark, separate from canonical
call publication and the earlier two-chunk functional check. It uses the same
AMI ES2004a seconds 300–600 with four annotated speakers and overlapping speech.
No speaker count, ground-truth identity, name mapping or microphone track is
passed to either model. Scoring uses one permutation over all 300 seconds.

The native candidate is frozen 166/eager, checkpoint 60d858, seed 42,
context 32768 and global generated-token budget 4096. Its actual binary/ELF,
checkpoint metadata, source audio and component GPU proof are captured. One
retained decoder session spans every 22-frame chunk plus 4-frame lookahead;
there is no 102-chunk reset. Output timing is explicitly chunk_bounds. No word
times, forced alignment, speaker linker or lexical cleanup is invented.

Both engines consume the same canonical mono 24 kHz PCM16 derivative. The new
reference copy changes only audio_sha256 and adds the source-transform receipt;
all annotations/times and the original source/gold hashes are preserved. The
original 16 kHz fixture/reference files are unchanged. Paths on compute:

- streaming-fixtures/ami-es2004a-overlap24k-r1/audio.wav
- streaming-fixtures/ami-es2004a-overlap24k-r1/reference.json
- streaming-fixtures/ami-es2004a-overlap24k-r1/source.json

The derived audio SHA256 is
3095bf1b3a7fc1d8e25d68f37f5146bd5882fcfb1db391ed97b6fbd5415a69da.
Source receipt contains the exact FFmpeg 8.1.2 transform and verified original
hashes. With 24 kHz input, both providers receive the same PCM floats and no extra
resampler or amplitude normalization is requested.

Native capture uses the ordinary Gufo transcribe --format json path, preserving
its whole raw_model_text, visible text, every original typed row, timings,
processed-chunk count, incomplete flag and actual GPU proof. Failure stdout and
stderr are exclusively created too. CLI wall time includes cold model load;
this is unpaced recording replay, not live first-word latency.

Exact six nonlexical event rows follow the offline policy: Silence,
Environmental Sounds, Human Sounds, Music, Footsteps and Noise, each in square
brackets. Those rows remain in native_typed_segments/non_speech_events; only
speech rows enter DER. Their bounds and speaker IDs are unchanged. Unknown
bracketed speech and missing speakers remain as unattributed text/activity.

The optional transcription_segments scoring view uses literal visible text
between model Speaker N: markers, with no inserted spaces or spelling repair.
It can join a word split across chunks; its bounds are only the union of the
actual contributing chunk bounds. DER always uses the original speech rows.
This view affects cpWER only, never TCP-WER without genuine word timestamps.
Raw/typed text reconciliation fails closed if any lexical characters are lost.

The source adapter is vibevoice_streaming_bench.py, with 19 passing CPU tests
across test_vibevoice_streaming_bench and test_score under compute runtime-test.
GPU jobs must use the existing gpu_step.sh lock and gpu_memory.py wrapper.
The first launcher attempt failed before model load because its memory-helper
path was unstaged; its log is retained. The corrected native pilot is r2.

For the original Torch comparator, use the installed legacy runtime reader and
vibevoice_reference.py with these explicit controls (under the GPU lock):

    --audio streaming-fixtures/ami-es2004a-overlap24k-r1/audio.wav
    --fixture-id ami-es2004a-overlap
    --model-dir /var/lib/local-models/vibevoice-asr-streaming-7b-bf16
    --model-revision 60d858b518b4e19d404af3737f848fc185b30177
    --mode recording --session-chunks 0 --attention eager --noise-seed 42
    --max-new-tokens 256 --language en --context ''
    --output runs/vibevoice-streaming-original-overlap-r1.json

Reference defaults retain the historical SDPA/102-chunk-reset behavior, so the
explicit switches above matter. Both new pilots compose the same English hint
in the original streaming prompt. They preserve the same per-window Gaussian
scale-mixture sampling protocol, but Torch and native PRNG draws are different;
this is task quality, not captured-noise numerical parity. Original chunk token
IDs/raw excluding the helper's unexposed terminal are retained without forging
an EOS/chunk-end ID. The original pilot waits for its own authorized GPU slot.

Score with the existing scoring-venv and the staged updated score.py:

    --reference streaming-fixtures/ami-es2004a-overlap24k-r1/reference.json
    --hypothesis runs/vibevoice-streaming-native-overlap166-r2.json
    --output runs/vibevoice-streaming-native-overlap166-r2-score.json

Report zero-collar and plus/minus 250 ms DER with overlap, speaker count, cpWER,
completion/coverage, raw/gpu receipts and timing scope. Coarse chunks cannot
establish word-boundary accuracy or production call qualification. The
canonical client correctly rejects this timestamp contract for publication.

The native r2 run completed all 103 chunks with verified HIP encoder/decoder
execution and unchanged source audio. It generated 1418 tokens in 183.39 s
including 23.06 s model load; inference was 160.12 s (RTF 0.534). Those numbers
measure one process and include no first-word latency claim.

Task quality is poor despite successful execution: DER is 81.40% at zero
collar and 80.62% at plus/minus 250 ms; cpWER is 114.65%. Of 132 native rows,
131 use speaker:0 and one uses speaker:1, against four annotated speakers.
The 614 transcript words reconcile to 75 literal lexical ranges; no event row
was excluded in this run. This demonstrates severe speaker collapse. It does
not support a useful-diarization claim for the native Streaming path. The
original same-protocol Torch SDPA comparator below reproduces the collapse.

Evidence is retained on compute under runs/vibevoice-streaming-native-overlap166-r2*
and checksum-preserved on NAS in /tmp/gufo-vibevoice-research/streaming-full166-r2.
The GPU lock was released before scoring; no subsequent GPU job is queued by
this pilot preparation task. Publication and Microsoft model profiles remain
pending the broader task-quality gates.

The authorized original Torch SDPA comparator is now complete too: 103 chunks,
300 seconds, no resets, same canonical input/English hint/seed, with all raw
chunk events retained. It has 130 speech rows (127 speaker:0, three speaker:1),
619 literal transcript words and 77 lexical ranges. DER is 83.10% / 82.64%
(zero / plus/minus 250 ms collar); cpWER is 115.49%. Process wall time is
126.40 s, including 5.93 s load; measured per-chunk compute totals 117.56 s.
Neither run provides genuine word times, so TCP-WER remains unscored.

This reproduces the main speaker-collapse phenomenon in the official SDPA
implementation on this protocol. The failure is not explained solely by the
native eager-attention path. Different sampled PRNG draws and arithmetic still
prevent an exact numerical parity assertion. These observations establish no
useful four-speaker diarization claim for either Streaming setup and give no
reason to expect an untested AOT switch to repair it. The offline provider's
separate successful AOT qualification does not qualify Streaming task quality.

Original evidence is under runs/vibevoice-streaming-original-sdpa-overlap-r1*
on compute and checksum-preserved under
/tmp/gufo-vibevoice-research/streaming-original-sdpa-overlap-r1 on NAS. The GPU
was released before CPU scoring; no second comparator or AOT pilot was queued.
