#!/usr/bin/env python3
"""Microsoft's offline VibeVoice-ASR-HF native speaker/timestamp reference.

Uses Transformers' processor and unmodified model checkpoint on one complete
recording. Malformed/truncated model JSON is retained and marked partial;
the processor's complete-segment salvage never turns truncation into success.
"""

from __future__ import annotations

import json
import math
import os
import time

from diarizer_common import arguments, capture, load_pcm


MODEL = "microsoft/VibeVoice-ASR-HF"
REVISION = "f22241c2062b3b25272bf117397e03d73381037a"
# Explicit nonlexical rich-output events, retained verbatim outside words-only
# speech scoring. Unknown bracketed text is not silently treated as an event.
NON_SPEECH_EVENTS = frozenset({"[Silence]", "[Environmental Sounds]", "[Human Sounds]", "[Music]",
                              "[Footsteps]", "[Noise]"})


def native_segments(parsed, duration):
    """Keep explicit silence as an event, never invent a speaker for it."""
    segments, events, invalid = [], [], []
    for index, item in enumerate(parsed):
        try:
            start, end = float(item["Start"]), float(item["End"])
            text = item["Content"]
            if (not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start
                    or end > duration + 0.02 or not isinstance(text, str)):
                raise ValueError("invalid native segment values")
            if text.strip() in NON_SPEECH_EVENTS:
                events.append(dict(item))
                continue
            speaker = item["Speaker"]
            if isinstance(speaker, bool) or not isinstance(speaker, (str, int)):
                raise ValueError("invalid native speaker")
            segments.append({"start": start, "end": min(end, duration),
                             "speaker": str(speaker), "text": text})
        except (KeyError, TypeError, ValueError) as error:
            invalid.append({"index": index, "reason": str(error)})
    return segments, events, invalid
# Transformers 5.28 dispatches this dictionary by exact sub-config name.
# The acoustic/semantic tokenizers are convolutional models, so a global
# SDPA request incorrectly makes them reject construction.
ATTENTION_IMPLEMENTATION = {"text_config": "sdpa"}


def run(args, result, emit):
    result["produces_text"] = True
    if args.mode != "recording" or args.paced:
        raise ValueError("VibeVoice-ASR-HF accepts finished recordings only")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    import transformers
    from transformers import AutoProcessor, VibeVoiceAsrForConditionalGeneration

    if not torch.version.hip or not torch.cuda.is_available():
        raise RuntimeError("this adapter requires visible ROCm GPU; no CPU fallback")
    audio, duration, audio_metadata = load_pcm(args.audio, 24000)
    result["audio_duration"] = duration
    if not 0 < duration <= 3600:
        raise ValueError("offline VibeVoice reference accepts 0 < duration <= 3600 seconds")
    before_load = time.monotonic()
    result["runtime"]["attention_requested"] = ATTENTION_IMPLEMENTATION
    processor = AutoProcessor.from_pretrained(str(args.model_dir), local_files_only=True)
    model, loading = VibeVoiceAsrForConditionalGeneration.from_pretrained(
        str(args.model_dir), dtype=torch.bfloat16, attn_implementation=ATTENTION_IMPLEMENTATION,
        local_files_only=True, output_loading_info=True,
    )
    errors = {key: loading.get(key) for key in ("missing_keys", "mismatched_keys", "error_msgs") if loading.get(key)}
    if errors:
        raise RuntimeError(f"checkpoint load failed: {errors}")
    model.to("cuda").eval()
    torch.cuda.synchronize()
    if model.device.type != "cuda":
        raise RuntimeError("model was not placed on ROCm GPU")
    if args.acoustic_tokenizer_chunk_size:
        # Current pinned source reads this config field. The model-card's older
        # `tokenizer_chunk_size` spelling is not silently assumed equivalent.
        model.config.acoustic_tokenizer_chunk_size = args.acoustic_tokenizer_chunk_size
    runtime = result["runtime"]
    runtime.update(audio_metadata, expected_hf_revision=REVISION,
                   torch=torch.__version__, rocm=torch.version.hip,
                   transformers=transformers.__version__, dtype="bfloat16",
                   attention={"root": model.config._attn_implementation,
                              **{name: getattr(model.model, name).config._attn_implementation
                                 for name in ("language_model", "acoustic_tokenizer_encoder", "semantic_tokenizer_encoder")}},
                   device=torch.cuda.get_device_name(), load_seconds=time.monotonic() - before_load,
                   unexpected_checkpoint_keys=len(loading.get("unexpected_keys", [])), seed=42,
                   max_new_tokens=args.max_new_tokens,
                   acoustic_tokenizer_chunk_size=model.config.acoustic_tokenizer_chunk_size)
    torch.manual_seed(42)
    torch.cuda.reset_peak_memory_stats()
    before_inference = time.monotonic()
    inputs = processor.apply_transcription_request(
        audio=audio, prompt=args.context or None, audio_kwargs={"sampling_rate": 24000},
    ).to(model.device, model.dtype)
    torch.cuda.synchronize()
    before_generate = time.monotonic()
    with torch.inference_mode():
        output = model.generate(**inputs, max_new_tokens=args.max_new_tokens,
                                do_sample=False, num_beams=1, use_cache=True)
    torch.cuda.synchronize()
    generation_seconds = time.monotonic() - before_generate
    generated = output[0, inputs["input_ids"].shape[1]:]
    ids = generated.tolist()
    raw = processor.decode(generated, return_format="raw")
    plain = processor.decode(generated, return_format="raw", skip_special_tokens=True)
    parsed = processor.decode(generated, return_format="parsed")
    emit({"event": "generated", "text": raw, "generated_ids": ids,
          "native_parsed_output": parsed, "generation_seconds": generation_seconds})
    result["raw_text"] = raw
    if isinstance(plain, list):
        plain = plain[0]
    cleaned = plain.strip()
    if cleaned.startswith("assistant"):
        cleaned = cleaned[len("assistant"):].strip()
    strict_json = True
    try:
        strict_parsed = json.loads(cleaned)
        strict_json = isinstance(strict_parsed, list)
    except json.JSONDecodeError:
        strict_json = False
    if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
        result["error"] = {"type": "InvalidModelOutput", "message": "native processor could not parse speaker/timestamp JSON"}
        parsed = []
    result["segments"], result["non_speech_events"], invalid = native_segments(parsed, duration)
    eos = model.generation_config.eos_token_id
    eos = [eos] if isinstance(eos, int) else (eos or [])
    terminated = bool(ids and ids[-1] in eos)
    completed = strict_json and terminated and not invalid and "error" not in result
    result["status"] = "complete" if completed else "partial"
    # A full model invocation inspected all audio; valid parsed time coverage is
    # recorded separately so late transcript omissions remain scoring errors.
    result["covered_until"] = duration if completed else max((row["end"] for row in result["segments"]), default=0.0)
    runtime.update(processor_seconds=before_generate - before_inference,
                   generation_seconds=generation_seconds,
                   inference_wall_seconds=time.monotonic() - before_inference,
                   compute_rtf=generation_seconds / duration,
                   generated_tokens=len(ids), terminated_with_eos=terminated,
                   strict_json_complete=strict_json, invalid_segments=invalid,
                   normalization_version=4,
                   peak_gpu_memory_bytes=torch.cuda.max_memory_allocated(),
                   peak_gpu_reserved_bytes=torch.cuda.max_memory_reserved())
    result["limitations"] = ["Timestamps are model-generated utterance boundaries, not forced-aligned word times."]


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--max-new-tokens", type=int, default=16384)
    parser.add_argument("--context", default="")
    parser.add_argument("--acoustic-tokenizer-chunk-size", type=int)
    options = parser.parse_args()
    if options.max_new_tokens < 1:
        parser.error("--max-new-tokens must be positive")
    if options.acoustic_tokenizer_chunk_size is not None and (
            options.acoustic_tokenizer_chunk_size < 3200 or options.acoustic_tokenizer_chunk_size % 3200):
        parser.error("--acoustic-tokenizer-chunk-size must be a positive multiple of 3200")
    raise SystemExit(capture(options, MODEL, "native", run))
