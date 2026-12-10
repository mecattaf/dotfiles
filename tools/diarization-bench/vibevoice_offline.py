#!/usr/bin/env python3
"""Microsoft's offline VibeVoice-ASR-HF native speaker/timestamp reference.

Uses Transformers' processor and unmodified model checkpoint on one complete
recording. Malformed/truncated model JSON is retained and marked partial;
the processor's complete-segment salvage never turns truncation into success.
"""

from __future__ import annotations

import json
import hashlib
import math
import os
from pathlib import Path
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


def native_context(context: str, language: str) -> str:
    if len(context.encode()) > 16384 or len(language.encode()) > 64 or any(x in language for x in "\r\n\0"):
        raise ValueError("context/language exceeds native prompt contract")
    if language:
        context += ("\n" if context else "") + "Spoken language hint: " + language
    if len(context.encode()) > 16384:
        raise ValueError("composed context exceeds native prompt contract")
    return context


def strict_transcript(text: str):
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate native JSON key: " + key)
            result[key] = value
        return result
    def constant(value):
        raise ValueError("non-finite native JSON constant: " + value)
    result = json.loads(text, object_pairs_hook=object_pairs, parse_constant=constant)
    if not isinstance(result, list) or not all(isinstance(item, dict) for item in result):
        raise ValueError("native JSON must be a list of records")
    return result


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
    attention = {"text_config": args.text_attention}
    result["runtime"]["attention_requested"] = attention
    processor = AutoProcessor.from_pretrained(str(args.model_dir), local_files_only=True)
    model, loading = VibeVoiceAsrForConditionalGeneration.from_pretrained(
        str(args.model_dir), dtype=torch.bfloat16, attn_implementation=attention,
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
                   unexpected_checkpoint_keys=len(loading.get("unexpected_keys", [])), seed=args.noise_seed,
                   noise_mode=args.noise_mode,
                   noise_source="official_mean" if args.noise_mode == "mean" else ("replayed_additive_bf16" if args.noise_input else "official_torch_sigma_vae"),
                   max_new_tokens=args.max_new_tokens,
                   acoustic_tokenizer_chunk_size=model.config.acoustic_tokenizer_chunk_size)
    torch.manual_seed(args.noise_seed)
    torch.cuda.reset_peak_memory_stats()
    before_inference = time.monotonic()
    context = native_context(args.context, args.language)
    runtime.update(context=context, request_context=args.context, language_hint=args.language)
    inputs = processor.apply_transcription_request(
        audio=audio, prompt=context or None, audio_kwargs={"sampling_rate": 24000},
    ).to(model.device, model.dtype)
    if args.input_values:
        import numpy as np
        data = args.input_values.read_bytes()
        replay = np.frombuffer(data, dtype="<f4").copy()
        if replay.size != inputs["input_values"].numel() or not np.isfinite(replay).all():
            raise ValueError("replayed normalized waveform shape/values differ")
        inputs["input_values"] = torch.from_numpy(replay).reshape(inputs["input_values"].shape).to(model.device, model.dtype)
        runtime["normalized_input_replay_sha256"] = hashlib.sha256(data).hexdigest()
    hook, replay_calls = None, []
    if args.noise_input:
        import numpy as np
        data = args.noise_input.read_bytes()
        values = np.frombuffer(data, dtype="<f4").copy()
        if values.size % 64 or not np.isfinite(values).all():
            raise ValueError("invalid additive noise replay")
        replay_noise = torch.from_numpy(values).reshape(1, -1, 64).to(model.device, model.dtype)
        runtime["additive_noise_replay_sha256"] = hashlib.sha256(data).hexdigest()
        def replay_projector(_module, values):
            if values[0].shape != replay_noise.shape:
                raise ValueError("replayed additive noise shape differs from acoustic latents")
            replay_calls.append(1)
            return (values[0] + replay_noise, values[1])
        hook = model.model.multi_modal_projector.register_forward_pre_hook(replay_projector)
    torch.cuda.synchronize()
    before_generate = time.monotonic()
    try:
        with torch.inference_mode():
            output = model.generate(**inputs, max_new_tokens=args.max_new_tokens,
                                    do_sample=False, num_beams=1, use_cache=True,
                                    sample=args.noise_mode == "sample" and not args.noise_input)
    finally:
        if hook is not None:
            hook.remove()
    if args.noise_input and len(replay_calls) != 1:
        raise RuntimeError("additive noise replay did not run exactly once")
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
        strict_transcript(cleaned)
    except (ValueError, json.JSONDecodeError) as error:
        strict_json = False
        runtime["strict_json_error"] = str(error)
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
                   normalization_version=5,
                   peak_gpu_memory_bytes=torch.cuda.max_memory_allocated(),
                   peak_gpu_reserved_bytes=torch.cuda.max_memory_reserved())
    result["limitations"] = ["Timestamps are model-generated utterance boundaries, not forced-aligned word times."]


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--max-new-tokens", type=int, default=16384)
    parser.add_argument("--context", default="")
    parser.add_argument("--language", default="")
    parser.add_argument("--noise-mode", choices=("sample", "mean"), default="sample")
    parser.add_argument("--noise-seed", type=int, default=42)
    parser.add_argument("--noise-input", type=Path)
    parser.add_argument("--input-values", type=Path)
    parser.add_argument("--text-attention", choices=("sdpa", "eager"), default="sdpa")
    parser.add_argument("--acoustic-tokenizer-chunk-size", type=int)
    options = parser.parse_args()
    if not 0 < options.max_new_tokens <= 65536:
        parser.error("--max-new-tokens must be1..65536")
    if options.noise_seed < 0 or options.noise_seed > 2**64 - 1:
        parser.error("--noise-seed must be an unsigned64-bit value")
    if options.noise_mode == "mean" and options.noise_input:
        parser.error("--noise-input cannot be combined with --noise-mode mean")
    try:
        native_context(options.context, options.language)
    except ValueError as error:
        parser.error(str(error))
    if options.acoustic_tokenizer_chunk_size is not None and (
            options.acoustic_tokenizer_chunk_size < 3200 or options.acoustic_tokenizer_chunk_size % 3200):
        parser.error("--acoustic-tokenizer-chunk-size must be a positive multiple of 3200")
    raise SystemExit(capture(options, MODEL, "native", run))
