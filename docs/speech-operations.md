# Speech and calls

Keep dictation, wake listeners and voice enrollment off. Do not send private audio or transcripts to external providers.

## Speech output

On NAS resolve `utility-path speech`. The queue accepts atomically published Markdown under `intake`. A queued file proves submission only. Check receipts for synthesis and playback. Respect quiet hours and call holds. Preserve the accepted voice, matched transcript and original [listening evidence](https://github.com/mecattaf/dotfiles/blob/2bbdefe4dcedd80ec36b298144d45bfe16af4f4c/docs/speech-operations.md#evidence-and-history).

[The production speech queue](../modules/qwen-tts.nix) and [Gufo TTS](../modules/gufo.nix) have different model requirements. Use [the storage procedure](nas/model-archive.md) for missing loans. Check `qwen-speech` and `qwen-speech-topology`.

## Finished calls

Inspect [the launcher](../home/dot_local/bin/call-diarize-start), [remote client](../home/dot_local/bin/call-diarize-remote) and [provider checks](nemotron-call-transcription.md). Protect the original recording and each raw decoder response. Verify transfer and hashes before [staging transcripts](../home/dot_local/bin/recording-transcript-stage). A publication failure retains scratch for explicit retry.

Check `$(utility-path recordings)/transcripts/CONTENT_ID/` for the transcript, review queue, manifest and private receipt. Preserve immutable revisions and restrictive permissions. Never overwrite an earlier result to resolve a disagreement. Run `call-diarize-start`.
