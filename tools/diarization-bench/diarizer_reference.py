#!/usr/bin/env python3
"""Optional Transformers reference for Nemotron 3 Diarization, local files only.

Requires a full safetensors checkpoint and Transformers with native
Nemotron3Diarization support. A Q8 GGUF cannot be loaded by this adapter.
Chunk extraction and cache carry follow the upstream Transformers guide;
threshold conversion is the processor's reference method, not NeMo's tuned
postprocessing recipe. Execute CPU and GPU jobs on the compute host only.
"""

from __future__ import annotations

import os
import time

from diarizer_common import arguments, capture, load_pcm, wait_for_audio


MODEL = "nvidia/Nemotron-3-Diarization"
EXPECTED_REVISION = "52a432672732425e4c19765b9fec9b5810e6f4ba"
TRANSFORMERS_REFERENCE = "c354f11433419623ffe961c10ff62c0293430883"


def chunks(audio, processor):
    """Upstream audio geometry, including the final unscored lookahead."""
    first_end = processor.num_samples_first_audio_chunk
    if len(audio) <= first_end:
        yield 0, len(audio), True, True
        return
    yield 0, first_end, True, False
    mel_frame = processor.num_mel_frames_per_step
    start = processor.audio_chunk_start(mel_frame)
    while start + processor.num_samples_per_audio_chunk <= len(audio):
        yield start, start + processor.num_samples_per_audio_chunk, False, False
        mel_frame += processor.num_mel_frames_per_step
        start = processor.audio_chunk_start(mel_frame)
    yield start, len(audio), False, True


def run(args, result, emit):
    result["produces_text"] = False
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    import transformers
    from transformers import AutoModelForAudioFrameClassification, AutoProcessor

    if args.device == "cuda" and (not torch.version.hip or not torch.cuda.is_available()):
        raise RuntimeError("requested ROCm GPU is unavailable; no CPU fallback")
    dtype = {"float32": torch.float32, "bfloat16": torch.bfloat16}[args.dtype]
    torch.manual_seed(42)
    audio, duration, audio_metadata = load_pcm(args.audio, 16000)
    result["audio_duration"] = duration
    load_started = time.monotonic()
    processor = AutoProcessor.from_pretrained(str(args.model_dir), local_files_only=True)
    processor.set_streaming_mode(args.streaming_mode)
    model, loading = AutoModelForAudioFrameClassification.from_pretrained(
        str(args.model_dir), dtype=dtype, attn_implementation="sdpa",
        local_files_only=True, output_loading_info=True,
    )
    errors = {key: loading.get(key) for key in ("missing_keys", "mismatched_keys", "error_msgs") if loading.get(key)}
    if errors:
        raise RuntimeError(f"checkpoint load failed: {errors}")
    model.to(args.device).eval()

    def synchronize():
        if args.device == "cuda":
            torch.cuda.synchronize()

    synchronize()
    if args.device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    runtime = result["runtime"]
    runtime.update(audio_metadata, torch=torch.__version__, rocm=torch.version.hip,
                   expected_hf_revision=EXPECTED_REVISION,
                   transformers=transformers.__version__,
                   transformers_reference=TRANSFORMERS_REFERENCE,
                   device=torch.cuda.get_device_name() if args.device == "cuda" else "cpu",
                   dtype=args.dtype, attention="sdpa", threshold=args.threshold,
                   seed=42,
                   load_seconds=time.monotonic() - load_started,
                   unexpected_checkpoint_keys=len(loading.get("unexpected_keys", [])),
                   postprocessing="Transformers processor.extract_speaker_dict threshold",
                   streaming_mode=args.streaming_mode if args.mode == "live" else None,
                   input_buffer_ms=processor.streaming_latency_ms if args.mode == "live" else None)
    runtime["offline_geometry"] = {key: getattr(model.config, key) for key in (
        "chunk_length", "chunk_right_context", "fifo_length", "speaker_cache_update_period")}
    frame_seconds = processor.feature_extractor.hop_length / processor.feature_extractor.sampling_rate
    inference_started = time.monotonic()
    compute_seconds = 0.0
    all_logits = []
    frame_offset = 0
    first_activity = None
    with torch.inference_mode():
        if args.mode == "recording":
            inputs = processor(audio, sampling_rate=16000).to(model.device, dtype=model.dtype)
            before = time.monotonic()
            outputs = model(**inputs)
            synchronize()
            compute_seconds = time.monotonic() - before
            logits = outputs.logits.float().cpu()
            all_logits.append(logits)
            emit({"event": "offline_frames", "frame_seconds": frame_seconds,
                  "logits": logits[0].tolist(), "compute_seconds": compute_seconds})
            segments = processor.extract_speaker_dict(logits, inputs.attention_mask.cpu(), args.threshold)[0]
            result["covered_until"] = duration
        else:
            speaker_cache = None
            for index, (start, end, first, last) in enumerate(chunks(audio, processor)):
                wait_for_audio(inference_started, end / 16000, args.paced)
                before = time.monotonic()
                inputs = processor(audio[start:end], sampling_rate=16000, is_streaming=True,
                                   is_first_audio_chunk=first, is_last_audio_chunk=last)
                inputs = inputs.to(model.device, dtype=model.dtype)
                # A short one-chunk recording must still select streaming mode.
                if first and last:
                    inputs["num_lookback_frames"] = 0
                outputs = model(**inputs, speaker_cache=speaker_cache)
                speaker_cache = outputs.speaker_cache
                synchronize()
                compute = time.monotonic() - before
                compute_seconds += compute
                logits = outputs.logits.float().cpu()
                all_logits.append(logits)
                event_seconds = time.monotonic() - inference_started
                if first_activity is None and (logits.sigmoid() > args.threshold).any().item():
                    first_activity = event_seconds
                emit({"event": "frames", "index": index, "frame_offset": frame_offset,
                      "frame_seconds": frame_seconds, "input_start": start / 16000,
                      "input_end": end / 16000, "last": last,
                      "compute_seconds": compute, "replay_event_seconds": event_seconds,
                      "logits": logits[0].tolist()})
                frame_offset += logits.shape[1]
                result["covered_until"] = duration if last else min(frame_offset * frame_seconds, duration)
            logits = torch.cat(all_logits, dim=1)
            segments = processor.extract_speaker_dict(logits, threshold=args.threshold)[0]
        result["segments"] = [
            {"start": max(0.0, item["Start"]), "end": min(duration, item["End"]),
             "speaker": str(item["Speaker"])}
            for item in segments if item["Start"] < duration and item["End"] > item["Start"]
        ]
    runtime.update(inference_wall_seconds=time.monotonic() - inference_started,
                   compute_seconds=compute_seconds, compute_rtf=compute_seconds / duration,
                   first_event_seconds=first_activity,
                   frames=sum(tensor.shape[1] for tensor in all_logits), frame_seconds=frame_seconds)
    if args.device == "cuda":
        runtime.update(peak_gpu_memory_bytes=torch.cuda.max_memory_allocated(),
                       peak_gpu_reserved_bytes=torch.cuda.max_memory_reserved())
    result["status"] = "complete"
    result["limitations"] = ["Reference processor uses a fixed probability threshold without tuned NeMo postprocessing.",
                              "Frame resolution is not an accuracy guarantee; this model provides no transcript."]


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--dtype", choices=("float32", "bfloat16"), default="float32")
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--streaming-mode", choices=("low_latency", "very_low_latency", "ultra_low_latency"), default="low_latency")
    options = parser.parse_args()
    if not 0 < options.threshold < 1:
        parser.error("--threshold must be between zero and one")
    raise SystemExit(capture(options, MODEL, "native", run))
