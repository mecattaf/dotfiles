#!/usr/bin/env python3
"""Immutable official VibeVoice component goldens; inference is never a service.

prompt-only is CPU preprocessing. Component capture requires explicit ROCm GPU;
callers own the external GPU lock. The exact sampled additive BF16 VAE noise is
exported for native diagnostic replay, separating arithmetic from PRNG streams.
"""
from __future__ import annotations
import argparse, hashlib, json, os
from pathlib import Path

REVISION = "f22241c2062b3b25272bf117397e03d73381037a"


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--prompt-only", action="store_true")
    p.add_argument("--audio", type=Path)
    p.add_argument("--seconds", type=float, default=3)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import numpy as np
    import torch
    import transformers
    from transformers import AutoProcessor
    processor = AutoProcessor.from_pretrained(args.model, local_files_only=True)
    args.out.mkdir(exist_ok=False)
    if args.prompt_only:
        fixtures = []
        for tokens, duration, context in [(1, 0.1, ""), (23, 3.0, ""), (451, 60.03, "Héllo GPU42 café e\u0301 １２３"), (2, 0.27, "raw <|box_start|> markup")]:
            # Use the actual pinned Jinja template and tokenizer, replacing
            # its processor expansion with the requested exact placeholder count.
            rendered = processor.apply_transcription_request(audio="unused.wav", prompt=context or None, tokenize=False)[0]
            rendered = rendered.replace("<|AUDIO_DURATION|>", f"{duration:.2f}")
            rendered = rendered.replace("<|box_start|>", "<|box_start|>" * tokens, 1)
            ids = processor.tokenizer.encode(rendered, add_special_tokens=False)
            fixtures.append(dict(audio_tokens=tokens, seconds=duration, context=context, input_ids=ids))
        (args.out / "prompts.json").write_text(json.dumps(fixtures, ensure_ascii=False, indent=2) + "\n")
        print("Official CPU prompt goldens captured")
        return
    if not args.audio or not 0 < args.seconds <= 120:
        p.error("component capture needs --audio and 0 < --seconds <= 120")
    if not torch.version.hip or not torch.cuda.is_available():
        raise RuntimeError("component capture requires ROCm GPU, no CPU fallback")
    from transformers import VibeVoiceAsrForConditionalGeneration
    from diarizer_common import load_pcm
    from unittest.mock import patch
    audio, _, _ = load_pcm(args.audio, 24000)
    audio = audio[:round(args.seconds * 24000)]
    model, loading = VibeVoiceAsrForConditionalGeneration.from_pretrained(
        args.model, dtype=torch.bfloat16, local_files_only=True,
        attn_implementation={"text_config": "eager"}, output_loading_info=True)
    if any(loading.get(k) for k in ("missing_keys", "mismatched_keys", "error_msgs")):
        raise RuntimeError(f"checkpoint mismatch: {loading}")
    model.to("cuda").eval()
    inputs = processor.apply_transcription_request(audio=audio, audio_kwargs={"sampling_rate": 24000}).to("cuda", torch.bfloat16)
    captured = {}
    def projector_hook(_module, values):
        captured["acoustic"] = values[0].detach().clone()
        captured["semantic"] = values[1].detach().clone()
    def projector_output(_module, _values, output):
        captured["projected"] = output.detach().clone()
    def layer_output(_module, _values, output):
        captured["layer0"] = (output[0] if isinstance(output, tuple) else output).detach().clone()
    hooks = [model.model.multi_modal_projector.register_forward_pre_hook(projector_hook),
             model.model.multi_modal_projector.register_forward_hook(projector_output),
             model.model.language_model.layers[0].register_forward_hook(layer_output)]
    original_randn, original_like = torch.randn, torch.randn_like
    def randn(*a, **kw):
        value = original_randn(*a, **kw)
        captured["noise_scalar"] = value.detach().clone()
        return value
    def randn_like(*a, **kw):
        value = original_like(*a, **kw)
        captured["noise_standard"] = value.detach().clone()
        return value
    torch.manual_seed(args.seed)
    try:
        with torch.inference_mode(), patch.object(torch, "randn", randn), patch.object(torch, "randn_like", randn_like):
            result = model(**inputs, use_cache=False, sample=True)
    finally:
        for hook in hooks:
            hook.remove()
    sigma = model.config.acoustic_tokenizer_encoder_config.vae_std * captured["noise_scalar"]
    noise = sigma[:, None, None] * captured["noise_standard"]
    if noise.shape != captured["acoustic"].shape:
        raise RuntimeError("captured sigma-VAE draw geometry differs")
    arrays = dict(input=inputs["input_values"], noise=noise, acoustic=captured["acoustic"],
                  semantic=captured["semantic"], projected=captured["projected"],
                  layer0=captured["layer0"], logits=result.logits[0, -1])
    receipts = {}
    for name, value in arrays.items():
        data = value.float().cpu().contiguous().numpy().astype("<f4").tobytes()
        (args.out / f"{name}.f32").write_bytes(data)
        receipts[name] = dict(shape=list(value.shape), sha256=hashlib.sha256(data).hexdigest())
    prompt = inputs["input_ids"][0].cpu().numpy().astype("<u4").tobytes()
    (args.out / "prompt.u32").write_bytes(prompt)
    receipt = dict(model="microsoft/VibeVoice-ASR-HF", expected_revision=REVISION,
                   audio=str(args.audio), audio_sha256=hashlib.sha256(args.audio.read_bytes()).hexdigest(),
                   seconds=len(audio)/24000, seed=args.seed, dtype="bfloat16", attention="eager",
                   torch=torch.__version__, transformers=transformers.__version__, rocm=torch.version.hip,
                   device=torch.cuda.get_device_name(), arrays=receipts,
                   prompt_sha256=hashlib.sha256(prompt).hexdigest(),
                   first_token=int(result.logits[0,-1].argmax()), captured_noise="actual_additive_bf16")
    (args.out / "receipt.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print("Official GPU component goldens captured")

if __name__ == "__main__":
    main()
