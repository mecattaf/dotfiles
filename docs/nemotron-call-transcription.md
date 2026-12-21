# Qualify call transcription

Check [the pinned extensions](../flake.nix) and [route configuration](../modules/gufo-nemotron-speech.nix). The default is NVIDIA Nemotron. Select Microsoft VibeVoice explicitly. Use [frozen public fixtures](diarization-fixtures-scoring.md) for evaluation. Run providers sequentially in an idle window with distinct output directories. Preserve checkpoint, provider and client revisions.

- Verify actual GPU execution as well as end-to-end speaker activity, alignment, overlaps and completeness. Short component tests cannot establish quality.
- Retain anonymous speakers, rich events, native timings and raw responses. Microsoft returns utterances. Never fabricate word times or infer identities from microphone channels.
- Review malformed, incomplete, unaligned or truncated output and timing anomalies. Preserve disagreement as separate candidates until reference evidence is available.
- Follow the [publication contract](speech-operations.md#finished-calls). For thresholds and past measurements, consult the [qualification record](https://github.com/mecattaf/dotfiles/blob/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs/nemotron-call-transcription.md).
