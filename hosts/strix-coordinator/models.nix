# The models on the Strix. Uncomment what you want, deploy, then load it from
# the NAS: `ssh strix-coordinator sudo local-models-borrow --dry-run`, and the
# same with `--yes`. Sizes are what the borrow copies.
{
  # A line is a route on :8731 and the loan of its weights, by API model ID.
  services.gufo.roster = [
    # "qwen3.8-flash-next" # 115 GB: the text model every client asks for
    # "muse-glimmer-1.5-30b-int4" # 18 GB: Meta's text and image model, with its draft
    # "qwen3-embedding-8b" # 8 GB: embeddings
    # "qwen3-asr-1.7b" # 4.7 GB: transcription, no speaker labels
    # "dots-scribe-mini" # 4.7 GB: transcription with speakers, up to 20 minutes
    # "dots-scribe" # 63 GB: the larger one, slower than the recording itself
    # "qwen3-tts-12hz-1.7b-base" # 4.5 GB: speech in the K-2SO voice
    # "Qwen-Image-2.1" # 33 GB: images
  ];

  # Finished calls. NVIDIA Nemotron (22 GB) is the default, with speakers and
  # word times. Microsoft VibeVoice (18 GB) is the explicit
  # `--asr-model vibevoice-asr`; drop its line to leave it out. Both routes
  # come from this block, not from the roster.
  # services.gufo-nemotron-speech = {
  #   enable = true;
  #   useForCalls = true;
  #   microsoft.offline.enable = true;
  # };

  # The live voice of the seat, outside Gufo and :8731 (2.7 GB).
  # services.qwen-tts.enable = true;

  # Loans without a route: weights on the disk, for work done by hand.
  services.local-models.artifacts = [
    # "hy-memory-30b-a3b-bf16" # 60 GB: for its native Gufo extension
    # "d3-ultra-bf16" # 52 GB: the D3 member of the REAX 1.4 ensemble
    # "vibevoice-asr-streaming-7b-bf16" # 17 GB: the older comparison, `nix run .#call-diarize-reference`
  ];
}
