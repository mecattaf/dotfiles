# The models on the Strix. Uncomment what you want, deploy, then load it from
# the NAS: `ssh strix-coordinator sudo local-models-borrow --dry-run`, and the
# same with `--yes`. Sizes are what the borrow copies.
{
  imports = [ ./gufo-models.nix ]; # how each of them is served

  # A line is a route on :8731 and the loan of its weights, by API model ID.
  services.gufo.roster = [
    # Tom's eleven (2027-01-01), 245 GB together with the two Granite below.
    "hy4.1-flash" # 147 GB: text and images
    "nemochonk-nano-95b" # 60 GB: text and images, the faster of the two
    "embeddinggemma-2" # 1.5 GB: embeddings of text, images, audio and video
    "qwen3-embedding-8b" # 8 GB: text embeddings
    "qwen3-reranker-0.6b" # 1.2 GB: orders search results
    "qwen3-asr-1.7b" # 4.7 GB: transcription, no speaker labels
    "qwen3-tts-12hz-1.7b-base" # 4.5 GB: speech in the K-2SO voice, which `speak` needs
    "privacy-filter" # 2.8 GB: personal details and secrets in text, on the NPU
    "qwen3guard-stream-0.6b" # 1.2 GB: unsafe text, on the NPU
    # Off until `nix build .#gufo-granite` has run once: it compiles ROCm's
    # Composable Kernel, which no cache has, and a deploy would wait for it.
    # "granite-docling-v2-2b" # page images to DocLang
    # "granite-vision-5.0-4b" # tables and charts in images

    # "qwen3.8-flash-next" # 115 GB: the text model every client asks for
    # "Qwen-Image-2.1" # 33 GB: images
    # "muse-glimmer-1.5-30b-int4" # 18 GB with its draft: text and images; off, on the NAS
    # "dots-scribe" # 63 GB: transcription with speakers, slow; off, on the NAS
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

  # Loans without a route: weights on the disk, for work done by hand.
  services.local-models.artifacts = [
    "granite-docling-v2-2b" # 5.4 GB: its route is off above
    "granite-vision-5.0-4b" # 8 GB: the same
    # "nemochonk-nano-95b-a7b-preview-spellbreak-lora" # 74 MB: NemoChonk's adapter, once Gufo takes it
    # "hy-memory-30b-a3b-bf16" # 60 GB: for its native Gufo extension
    # "d3-ultra-bf16" # 52 GB: the D3 member of the REAX 1.4 ensemble
    # "vibevoice-asr-streaming-7b-bf16" # 17 GB: the older comparison, `nix run .#call-diarize-reference`
  ];
}
