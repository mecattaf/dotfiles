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
    p.add_argument("--dtype", choices=("bfloat16", "float32"), default="bfloat16")
    p.add_argument("--text-attention", choices=("eager", "sdpa"), default="eager")
    p.add_argument("--input-values", type=Path)
    p.add_argument("--noise-input", type=Path)
    p.add_argument("--max-new", type=int, default=64)
    p.add_argument("--context", default="")
    p.add_argument("--language", default="")
    p.add_argument("--noise-mode", choices=("sample", "mean"), default="sample")
    p.add_argument("--teacher-logits-steps", type=int, default=0,
                   help="export this many raw per-step teacher logits (0 disables)")
    args = p.parse_args()
    token_limit = 2048 if args.teacher_logits_steps else 65536
    if not 0 < args.max_new <= token_limit or not 0 <= args.teacher_logits_steps <= 2048:
        p.error("token budget must be1..65536 (<=2048 with raw teacher logits); logit steps0..2048")
    if args.noise_mode == "mean" and args.noise_input:
        p.error("mean control cannot replay additive noise")
    if len(args.context.encode()) > 16384 or len(args.language.encode()) > 64 or any(x in args.language for x in "\r\n\0"):
        p.error("invalid native context/language hint")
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
    if not args.audio or not 0 < args.seconds <= 3600:
        p.error("component capture needs --audio and 0 < --seconds <= 3600")
    if not torch.version.hip or not torch.cuda.is_available():
        raise RuntimeError("component capture requires ROCm GPU, no CPU fallback")
    from transformers import VibeVoiceAsrForConditionalGeneration
    from diarizer_common import load_pcm
    from unittest.mock import patch
    audio, _, _ = load_pcm(args.audio, 24000)
    audio = audio[:round(args.seconds * 24000)]
    dtype = getattr(torch, args.dtype)
    model, loading = VibeVoiceAsrForConditionalGeneration.from_pretrained(
        args.model, dtype=dtype, local_files_only=True,
        attn_implementation={"text_config": args.text_attention}, output_loading_info=True)
    if any(loading.get(k) for k in ("missing_keys", "mismatched_keys", "error_msgs")):
        raise RuntimeError(f"checkpoint mismatch: {loading}")
    model.to("cuda").eval()
    context = args.context
    if args.language:
        context += ("\n" if context else "") + "Spoken language hint: " + args.language
    inputs = processor.apply_transcription_request(audio=audio, prompt=context or None,
        audio_kwargs={"sampling_rate": 24000}).to("cuda", dtype)
    if args.input_values:
        replay = np.fromfile(args.input_values, dtype="<f4").copy()
        if replay.size != inputs["input_values"].numel():
            raise RuntimeError("replayed waveform shape differs")
        inputs["input_values"] = torch.from_numpy(replay).reshape(inputs["input_values"].shape).to("cuda", dtype)
    replay_noise = None
    if args.noise_input:
        replay_noise = torch.from_numpy(np.fromfile(args.noise_input, dtype="<f4").copy()).reshape(1,-1,64).to("cuda", dtype)
    captured = {}
    strides = {}
    def linear_layout(name):
        def hook(_module, values):
            x = values[0]
            strides.setdefault(name, []).append(dict(shape=list(x.shape), stride=list(x.stride()), contiguous=x.is_contiguous()))
        return hook

    def projector_hook(_module, values):
        if replay_noise is not None:
            if values[0].shape != replay_noise.shape:
                raise RuntimeError("replayed noise shape differs")
            values = (values[0] + replay_noise, values[1])
        captured["acoustic"] = values[0].detach().clone()
        captured["semantic"] = values[1].detach().clone()
        return values
    def projector_output(_module, _values, output):
        captured["projected"] = output.detach().clone()
    def layer_output(_module, _values, output):
        captured["layer0"] = (output[0] if isinstance(output, tuple) else output).detach().clone()
    hooks = [model.model.multi_modal_projector.register_forward_pre_hook(projector_hook),
             model.model.multi_modal_projector.register_forward_hook(projector_output),
             model.model.language_model.layers[0].register_forward_hook(layer_output)]
    for name, module in model.named_modules():
        if isinstance(module, torch.nn.Linear) and ("multi_modal_projector" in name or "stem.stage.0.ffn" in name or "language_model.layers.0." in name):
            hooks.append(module.register_forward_pre_hook(linear_layout(name)))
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
            result = model(**inputs, use_cache=False,
                           sample=args.noise_mode == "sample" and replay_noise is None)
    finally:
        for hook in hooks:
            hook.remove()
    if args.noise_mode == "mean":
        noise = torch.zeros_like(captured["acoustic"])
    elif replay_noise is not None:
        noise = replay_noise
    else:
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
    (args.out / "component-receipt.json").write_text(json.dumps(dict(
        model="microsoft/VibeVoice-ASR-HF", expected_revision=REVISION,
        torch=torch.__version__, torch_git=getattr(torch.version, "git_version", None),
        transformers=transformers.__version__, dtype=args.dtype, seed=args.seed,
        attention=args.text_attention,
        arrays=receipts, linear_layouts=strides, linear_flatten_3d=os.environ.get("TORCH_LINEAR_FLATTEN_3D"), teacher_status="pending",
        context=context, native_language_hint=args.language, noise_mode=args.noise_mode,
        first_token=int(result.logits[0,-1].argmax())), indent=2)+"\n")
    # Teacher generation reuses these exact embeddings, preventing a second
    # stochastic encoder draw from contaminating decoder comparison.
    with torch.inference_mode():
        embedded = model.get_input_embeddings()(inputs["input_ids"])
        mask = inputs["input_ids"] == model.config.audio_token_id
        embedded[mask] = captured["projected"].reshape(-1, embedded.shape[-1])
        # The outer audio model does not expose inputs_embeds generation.
        # Construct only meta tensors, then borrow its existing Qwen modules;
        # this allocates no second checkpoint or extra GPU weight storage.
        from transformers import Qwen2ForCausalLM
        import copy
        with torch.device("meta"):
            teacher_model = Qwen2ForCausalLM(model.config.text_config)
        teacher_model.model = model.model.language_model
        teacher_model.lm_head = model.lm_head
        teacher_model.generation_config = copy.deepcopy(model.generation_config)
        teacher_model.eval()
        assert teacher_model.model is model.model.language_model
        assert teacher_model.lm_head is model.lm_head
        assert all(parameter.device.type == "cuda" for parameter in teacher_model.parameters())
        generation = teacher_model.generate(input_ids=inputs["input_ids"], inputs_embeds=embedded,
                                            attention_mask=inputs["attention_mask"], max_new_tokens=args.max_new,
                                            do_sample=False, num_beams=1, use_cache=True,
                                            return_dict_in_generate=bool(args.teacher_logits_steps),
                                            output_logits=bool(args.teacher_logits_steps))
        generated = generation.sequences if args.teacher_logits_steps else generation
    teacher = generated[0, inputs["input_ids"].shape[1]:].cpu().numpy().astype("<u4")
    if args.teacher_logits_steps:
        if len(generation.logits) != len(teacher):
            raise RuntimeError("raw teacher logit count differs from selected IDs")
        steps = min(args.teacher_logits_steps, len(teacher))
        # These are model logits, before any generation logits processors.
        # Native replays exactly the same previous IDs with its ordinary
        # one-token path, even if its own argmax would have diverged.
        raw_logits = torch.stack([x[0] for x in generation.logits[:steps]])
        data = raw_logits.float().cpu().contiguous().numpy().astype("<f4").tobytes()
        (args.out / "teacher_logits.f32").write_bytes(data)
        receipts["teacher_logits"] = dict(shape=list(raw_logits.shape), sha256=hashlib.sha256(data).hexdigest())
    (args.out / "teacher.u32").write_bytes(teacher.tobytes())
    (args.out / "teacher.json").write_text(json.dumps(dict(ids=teacher.tolist(),
        raw=processor.tokenizer.decode(teacher.tolist(), skip_special_tokens=False),
        plain=processor.tokenizer.decode(teacher.tolist(), skip_special_tokens=True)), ensure_ascii=False, indent=2)+"\n")
    receipt = dict(model="microsoft/VibeVoice-ASR-HF", expected_revision=REVISION,
                   audio=str(args.audio), audio_sha256=hashlib.sha256(args.audio.read_bytes()).hexdigest(),
                   seconds=len(audio)/24000, seed=args.seed, dtype=args.dtype, attention=args.text_attention, linear_layouts=strides,
                   context=context, native_language_hint=args.language, noise_mode=args.noise_mode,
                   torch_git=getattr(torch.version, "git_version", None),
                   torch=torch.__version__, transformers=transformers.__version__, rocm=torch.version.hip,
                   device=torch.cuda.get_device_name(), arrays=receipts,
                   prompt_sha256=hashlib.sha256(prompt).hexdigest(),
                   first_token=int(result.logits[0,-1].argmax()),
                   captured_noise="disabled_official_mean" if args.noise_mode == "mean" else ("replayed_additive" if replay_noise is not None else "actual_additive_bf16"),
                   teacher_logits_steps=min(args.teacher_logits_steps, len(teacher)),
                   teacher_sha256=hashlib.sha256(teacher.tobytes()).hexdigest())
    (args.out / "receipt.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print("Official GPU component goldens captured")

if __name__ == "__main__":
    main()
