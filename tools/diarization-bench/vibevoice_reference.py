#!/usr/bin/env python3
"""Run the installed Streaming-7B checkpoint on mixed mono public audio.

The model emits speaker-tagged text, not speech boundaries. Every segment is
therefore explicitly timed with its input chunk bounds. No near/far identity
rules, cleanup model, forced alignment or invented fine timestamps are used.
"""

from __future__ import annotations

import math
import os
import re
import time
from unittest.mock import patch

from diarizer_common import arguments, capture, load_pcm, wait_for_audio
from vibevoice_streaming_bench import chunk_rows, context_with_language, scoring_views


MODEL = "microsoft/VibeVoice-ASR-Streaming-7B"
REVISION = "60d858b518b4e19d404af3737f848fc185b30177"
SOURCE_REVISION = "1541f590c7099820f10ea012f48d2399282df69f"
RATE, FRAME, CHUNK_FRAMES, LOOKAHEAD_FRAMES = 24000, 3200, 22, 4
CHUNK, LOOKAHEAD = FRAME * CHUNK_FRAMES, FRAME * LOOKAHEAD_FRAMES
SPEAKER = re.compile(r"Speaker\s+(\d+)\s*:", re.IGNORECASE)


def run(args, result, emit):
    result["produces_text"] = True
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import numpy as np
    import torch
    import transformers
    from vibevoice.modular.modeling_vibevoice_asr import VibeVoiceASRForConditionalGeneration
    from vibevoice.processor.vibevoice_asr_processor import VibeVoiceASRProcessor

    if not torch.version.hip or not torch.cuda.is_available():
        raise RuntimeError("this adapter requires visible ROCm GPU; CPU fallback is forbidden")
    audio, duration, audio_metadata = load_pcm(args.audio, RATE)
    result.update(audio_duration=duration)
    if not args.session_chunks and duration > 480:
        raise ValueError("bounded pilot caps a single unrestarted streaming session at 8 minutes")
    import json
    geometry = json.loads((args.model_dir / "preprocessor_config.json").read_text())
    expected = {"target_sample_rate": RATE, "speech_tok_compress_ratio": FRAME,
                "chunk_frames": CHUNK_FRAMES, "lookahead_frames": LOOKAHEAD_FRAMES,
                "normalize_audio": False}
    if {key: geometry.get(key) for key in expected} != expected:
        raise ValueError("checkpoint streaming geometry does not match the pinned baseline")
    started_load = time.monotonic()
    tokenizer = VibeVoiceASRProcessor.from_pretrained(str(args.model_dir), local_files_only=True).tokenizer
    if tokenizer.text_chunk_end_id != 151665:
        raise ValueError("wrong streaming tokenizer")
    model, loading = VibeVoiceASRForConditionalGeneration.from_pretrained(
        str(args.model_dir), dtype=torch.bfloat16, attn_implementation=args.attention,
        local_files_only=True, output_loading_info=True,
    )
    errors = {key: loading.get(key) for key in ("missing_keys", "mismatched_keys", "error_msgs") if loading.get(key)}
    if errors:
        raise RuntimeError(f"checkpoint load failed: {errors}")
    model.to("cuda").eval()
    torch.cuda.synchronize()
    device = next(model.parameters()).device
    if device.type != "cuda":
        raise RuntimeError("model was not placed on ROCm GPU")
    runtime = result["runtime"]
    runtime.update(audio_metadata, hf_revision=REVISION, source_revision=SOURCE_REVISION,
                   torch=torch.__version__, rocm=torch.version.hip, transformers=transformers.__version__,
                   device=torch.cuda.get_device_name(device), dtype="bfloat16", attention=args.attention,
                   load_seconds=time.monotonic() - started_load, seed=args.noise_seed,
                   unexpected_checkpoint_keys=len(loading.get("unexpected_keys", [])),
                   chunk_seconds=CHUNK / RATE, lookahead_seconds=LOOKAHEAD / RATE,
                   max_new_tokens_per_chunk=args.max_new_tokens, native_timestamps=False,
                   session_chunks=args.session_chunks, session_resets=[],
                   effective_prompt_context=context_with_language(args.context, args.language),
                   noise_protocol="fresh signed Gaussian scale per window; independent latent normal; runtime PRNG differs from native",
                   raw_text_scope="visible concatenation; per-chunk original IDs/raw excluding unexposed stop are in raw events",
                   normalized_audio=False, publication_qualified=False)
    torch.manual_seed(args.noise_seed)
    torch.cuda.reset_peak_memory_stats(device)
    inference_started = time.monotonic()
    current_speaker = "unknown"
    compute_seconds = 0.0
    first_event = None
    text_fragments = []
    chunks = []
    exhausted = False
    with torch.inference_mode():
        state = model.init_streaming_state(tokenizer, context_info=context_with_language(args.context, args.language) or None)
        torch.cuda.synchronize(device)
        runtime["prompt_seconds"] = time.monotonic() - inference_started
        # Input replay begins after prompt initialization, as for a ready model.
        replay_started = time.monotonic()
        for index in range(math.ceil(len(audio) / CHUNK)):
            if args.session_chunks and index and index % args.session_chunks == 0:
                # Preserve the deployed 102-chunk reset contract. A new
                # anonymous identity space cannot be linked from ground truth.
                torch.manual_seed(args.noise_seed)
                reset_started = time.monotonic()
                state = model.init_streaming_state(tokenizer, context_info=context_with_language(args.context, args.language) or None)
                torch.cuda.synchronize(device)
                runtime["prompt_seconds"] += time.monotonic() - reset_started
                runtime["session_resets"].append(index * CHUNK / RATE)
                current_speaker = "unknown"
                emit({"event": "session_reset", "chunk": index, "audio_time": index * CHUNK / RATE})
            session = index // args.session_chunks if args.session_chunks else 0
            start_sample = index * CHUNK
            end_sample = min(start_sample + CHUNK, len(audio))
            available = min(start_sample + CHUNK + LOOKAHEAD, len(audio)) / RATE
            wait_for_audio(replay_started, available, args.paced)
            window = np.zeros(CHUNK + LOOKAHEAD, dtype=np.float32)
            samples = audio[start_sample : start_sample + CHUNK + LOOKAHEAD]
            window[: len(samples)] = samples
            before = time.monotonic()
            features = model.encode_speech(torch.from_numpy(window).to(device).unsqueeze(0))
            emitted_ids = []
            original_decode = tokenizer.decode
            def observed_decode(ids, *positional, **keywords):
                emitted_ids[:] = [int(value) for value in ids]
                return original_decode(ids, *positional, **keywords)
            with patch.object(tokenizer, "decode", observed_decode):
                text, state = model.streaming_generate_step(
                    audio_features=features, streaming_state=state, tokenizer=tokenizer,
                    max_new_tokens=args.max_new_tokens, temperature=0.0,
                )
            torch.cuda.synchronize(device)
            event_time = time.monotonic() - replay_started
            compute = time.monotonic() - before
            compute_seconds += compute
            if text.strip() and first_event is None:
                first_event = event_time
            token_count = len(emitted_ids)
            exhausted |= token_count >= args.max_new_tokens
            emit({"event": "chunk", "index": index, "text": text,
                  "input_start": start_sample / RATE, "input_end": end_sample / RATE,
                  "available_audio_until": available, "replay_event_seconds": event_time,
                  "compute_seconds": compute, "decoded_token_count": token_count,
                  "generated_ids_excluding_stop": emitted_ids,
                  "raw_excluding_stop": original_decode(emitted_ids, skip_special_tokens=False),
                  "stop_token": None, "stop_evidence": "official helper does not expose selected terminal",
                  "cached_tokens": int(state["past_key_values"].get_seq_length()),
                  "timing_kind": "chunk_bounds"})
            text_fragments.append(text)
            chunks.append(dict(start=start_sample / RATE, end=end_sample / RATE, text=text))
            # A speaker tag may precede text in the next chunk: carry its model
            # identity forward, without renumbering or using physical tracks.
            cursor = 0
            for match in SPEAKER.finditer(text):
                fragment = text[cursor : match.start()].strip()
                if fragment:
                    result["segments"].append({"start": start_sample / RATE, "end": end_sample / RATE,
                                               "speaker": f"session{session}/speaker{current_speaker}", "text": fragment})
                current_speaker = match.group(1)
                cursor = match.end()
            fragment = text[cursor:].strip()
            if fragment:
                result["segments"].append({"start": start_sample / RATE, "end": end_sample / RATE,
                                           "speaker": f"session{session}/speaker{current_speaker}", "text": fragment})
            result["covered_until"] = end_sample / RATE
    runtime.update(inference_wall_seconds=time.monotonic() - inference_started,
                   replay_wall_seconds=time.monotonic() - replay_started,
                   compute_seconds=compute_seconds, compute_rtf=compute_seconds / duration,
                   first_event_seconds=first_event,
                   peak_gpu_memory_bytes=torch.cuda.max_memory_allocated(device),
                   peak_gpu_reserved_bytes=torch.cuda.max_memory_reserved(device),
                   output_budget_suspected=exhausted)
    result["raw_text"] = "".join(text_fragments)
    if not args.session_chunks:
        visible, native_rows = chunk_rows(chunks)
        result.update(scoring_views(visible, native_rows, duration), visible_text=visible)
    result["status"] = "partial" if exhausted else "complete"
    result["limitations"] = ["No native timestamps: segment ranges are input chunk bounds and can lag speech.",
                              "Multiple speaker turns emitted together retain the same coarse chunk range."]


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--max-new-tokens", type=int, default=256)
    parser.add_argument("--context", default="")
    parser.add_argument("--language", default="")
    parser.add_argument("--attention", choices=("eager", "sdpa"), default="sdpa")
    parser.add_argument("--noise-seed", type=int, default=42)
    parser.add_argument("--session-chunks", type=int, default=102,
                        help="Deployed reset interval; zero requests one unrestarted session (max8min)")
    options = parser.parse_args()
    if options.session_chunks < 0 or options.max_new_tokens < 1 or not 0 <= options.noise_seed < 2**64:
        parser.error("--session-chunks must be nonnegative and --max-new-tokens positive")
    try:
        context_with_language(options.context, options.language)
    except ValueError as error:
        parser.error(str(error))
    raise SystemExit(capture(options, MODEL, "chunk_bounds", run))
