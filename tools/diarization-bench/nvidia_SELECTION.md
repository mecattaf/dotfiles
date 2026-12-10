The first reference uses NVIDIA's NeMo-Speech.cpp 0.3.1 at
`abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8`, with its pinned llama.cpp
`bd4f514db14d87fded667787a7a963bfbaa98e89`, Vulkan, the official IQ4_NL
decoder, and the matching F16 encoder. Exact artifacts and SHA-256 values
are in `nvidia_selection.json`.

This is the runtime's documented decoder precision for Vulkan. Its official
FP8/NVFP4 vLLM deployment instructions target NVIDIA CUDA, while this native
route can exercise AMD hardware without inventing a ROCm deployment. The
choice establishes a quantized quality reference; it does not establish
BF16 parity or Gufo performance.

MTP is the target's next-token prediction head. DFlash2 is a separate,
target-specific draft model. This runtime supports both on its patched CUDA
batched path; the upstream Vulkan path supports neither. The reference sets
`batched=false` and `mtp_draft=0`, with no draft file. Gufo's existing Bolt
74B LiLiCorr draft is not interchangeable with Transcribe's 30B DFlash2.
The Bolt extension supplies useful SSM, quantized-matrix and embedding-input
donors for a later port, but its geometry and tensor types are restricted.

Decoder attention has no positional rotation in the checked implementations:
the pinned llama.cpp `src/models/nemotron-h.cpp::build_attention_layer`
passes Q/K/V directly to `build_attn`, and Transformers
`NemotronHAttention.forward` also passes projected Q/K/V directly to its
attention interface. Its file defines `apply_rotary_pos_emb`, but the forward
method does not call it. The audio perception encoders use RoPE separately;
the decoder's configuration RoPE fields are insufficient evidence of use.

`nvidia_adapter.py` launches a single cold CLI invocation, preserves its exact
argv, logs and raw word JSON, and writes the shared scorer schema. It requests
the native built-in diarization prompt, English, all model-supported speakers
without revealing the reference speaker count,
32,768 context tokens for the 17.5-minute fixture, and the runtime's existing duration-derived output
budget (max(24, ceil(6*seconds - 1e-9)+24)). Audio remains one recording;
there is no independently decoded chunking or speaker relabeling.

Apply `nvidia_cli_details.patch` to the pinned source before the build. This
small benchmark serialization patch exposes fields the runtime already
computes: speaker-branch activity, overlap-retimed word streams, alignment
status and unaligned-word count. It changes no inference or alignment code.
Its SHA-256 is recorded in the selection manifest.

Word times are produced by the CTC head's forced alignment. Scored segments
come directly from the parallel speaker encoder's native 10 ms activity and
retain simultaneous speakers. Words come from `speaker_words`, preserving
overlap retiming; their `speaker_slot` links to the same `slot:N` labels used
by activity segments. Inline LLM speaker tags remain available separately.
Failed alignment or unaligned words mark the combined result partial.
Missing speaker labels remain `unknown`. Missing native activity fields
fail normalization instead of silently constructing activity from words.
Component latency, first-token latency and GPU peak memory stay null when
unmeasured; wall time and process host RSS are measured separately.

Build on compute only, using the checked Gufo package's existing dependencies
and Vulkan/SentencePiece packages from that same pinned nixpkgs input:

```sh
fleet-exec strix-coordinator --cwd /tmp/gufo-diarization-bench/NeMo-Speech.cpp -- df -h /nix
fleet-exec strix-coordinator --cwd /tmp/gufo-diarization-bench/NeMo-Speech.cpp -- nix develop --impure --file /tmp/gufo-diarization-bench/nvidia_build.nix --command /home/tom/.local/bin/runtime-test -- nice -n 19 bash scripts/configure.sh vulkan-asr -DNEMO_SPEECH_BUILD_SPEECHLM=ON -DNEMO_SPEECH_BUILD_MIC_CAPTURE=OFF -DNEMO_SPEECH_BUILD_HTTP=OFF -DNEMO_SPEECH_BUILD_TTS=OFF -DNEMO_SPEECH_BUILD_TESTS=OFF -DNEMO_SPEECH_BUILD_EXAMPLES=OFF -DGGML_NATIVE=OFF
fleet-exec strix-coordinator --cwd /tmp/gufo-diarization-bench/NeMo-Speech.cpp -- df -h /nix
fleet-exec strix-coordinator --cwd /tmp/gufo-diarization-bench/NeMo-Speech.cpp -- nix develop --impure --file /tmp/gufo-diarization-bench/nvidia_build.nix --command /home/tom/.local/bin/runtime-test -- nice -n 19 cmake --build --preset vulkan-asr --parallel 4 --target nemo-speech
```

Before a benchmark invocation the caller must hold
`/var/tmp/gufo-unlimited-svg/gpu.lock` and run through compute's runtime-test
with the GPU permissions required by that wrapper. The adapter starts no
server and downloads nothing. Use `--prepare-only` to write the reviewable
request without loading a model. Each output directory must be new.

Sources:

- [Official platforms and speculation](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8/docs/salm/models.md)
- [Memory and context settings](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8/docs/salm/configuration.md)
- [Native timing, speakers and prompts](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8/docs/salm/README.md)
- [Official artifact manifest](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/abb0523d8c9cd47737ebf0f6cbe389e5537ff0f8/models/index.json)
- [Pinned llama.cpp decoder attention](https://github.com/ggml-org/llama.cpp/blob/bd4f514db14d87fded667787a7a963bfbaa98e89/src/models/nemotron-h.cpp#L266)
- [Independent Transformers decoder attention](https://github.com/huggingface/transformers/blob/c354f11433419623ffe961c10ff62c0293430883/src/transformers/models/nemotron_h/modeling_nemotron_h.py#L983)
