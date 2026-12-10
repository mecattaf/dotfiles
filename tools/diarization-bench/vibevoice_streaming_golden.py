#!/usr/bin/env python3
"""Bounded official Streaming7B two-chunk oracle; never a model service.

Run only under the shared GPU lock with the existing installed reference
environment. Exact sampled additive BF16 noise is retained for native replay.
"""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

SOURCE = "1541f590c7099820f10ea012f48d2399282df69f"
CHECKPOINT = "60d858b518b4e19d404af3737f848fc185b30177"
HOP, CHUNK, LOOKAHEAD = 3200, 22 * 3200, 4 * 3200


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-new", type=int, default=256)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import numpy as np
    import torch
    from vibevoice.modular.modeling_vibevoice_asr import VibeVoiceASRForConditionalGeneration
    from vibevoice.modular.modular_vibevoice_tokenizer import VibeVoiceTokenizerEncoderOutput
    from vibevoice.processor.vibevoice_asr_processor import VibeVoiceASRProcessor
    from diarizer_common import load_pcm
    if not torch.version.hip or not torch.cuda.is_available():
        raise RuntimeError("reference capture requires ROCm GPU; no CPU fallback")
    config = json.loads((args.model / "preprocessor_config.json").read_text())
    if {key: config.get(key) for key in ("normalize_audio", "chunk_frames", "lookahead_frames", "speech_tok_compress_ratio", "target_sample_rate")} != {
            "normalize_audio": False, "chunk_frames": 22, "lookahead_frames": 4,
            "speech_tok_compress_ratio": 3200, "target_sample_rate": 24000}:
        raise RuntimeError("reference checkpoint streaming geometry differs")
    started = time.monotonic()
    tokenizer = VibeVoiceASRProcessor.from_pretrained(args.model, local_files_only=True).tokenizer
    if tokenizer.text_chunk_end_id != 151665:
        raise RuntimeError("original streaming tokenizer chunk end differs")
    model, loading = VibeVoiceASRForConditionalGeneration.from_pretrained(
        args.model, dtype=torch.bfloat16, attn_implementation="eager",
        local_files_only=True, output_loading_info=True)
    if any(loading.get(key) for key in ("missing_keys", "mismatched_keys", "error_msgs")):
        raise RuntimeError(f"checkpoint did not load cleanly: {loading}")
    model.to("cuda").eval()
    torch.cuda.synchronize()
    load_seconds = time.monotonic() - started
    audio, _, metadata = load_pcm(args.audio, 24000)
    if len(audio) < 2 * CHUNK:
        raise ValueError("two-chunk oracle needs at least5.867seconds of public audio")
    audio = audio[:2 * CHUNK].copy()
    receipts = {}

    def array(name, value):
        path = args.out / (name + ".f32")
        values = np.asarray(value, dtype="<f4")
        with path.open("xb") as out:
            out.write(values.tobytes())
        path.chmod(0o444)
        receipts[name] = dict(file=path.name, shape=list(values.shape), sha256=sha(path), bytes=path.stat().st_size)

    array("input", audio)
    noises, current_ids, samples, means = [], [], [], []
    original_decode = tokenizer.decode
    original_semantic = model.model.semantic_tokenizer.encode
    current_chunk = 0

    def sampled(self, dist_type="fix"):
        if dist_type != "gaussian":
            raise RuntimeError("streaming acoustic sampler is not original gaussian branch")
        # Exact seven operations of pinned source's Gaussian branch. Capture
        # the materialized additive BF16 tensor BEFORE the final BF16 addition.
        scale = torch.randn(self.mean.size(0), device=self.mean.device, dtype=self.mean.dtype) * (self.std / 0.8)
        while scale.dim() < self.mean.dim():
            scale = scale.unsqueeze(-1)
        additive = scale * torch.randn_like(self.mean)
        sampled_latents = self.mean + additive
        noises.append(additive.detach().float().cpu().contiguous().numpy())
        samples.append(sampled_latents.detach().float().cpu().contiguous().numpy())
        return sampled_latents, scale

    def semantic(*args, **kwargs):
        value = original_semantic(*args, **kwargs)
        means.append(value.mean.detach().float().cpu().contiguous().numpy())
        return value

    def decode(ids, *args, **kwargs):
        current_ids[:] = [int(value) for value in ids]
        return original_decode(ids, *args, **kwargs)

    torch.manual_seed(args.seed)
    torch.cuda.reset_peak_memory_stats()
    state = model.init_streaming_state(tokenizer)
    prompt_cached_tokens = int(state["past_key_values"].get_seq_length())
    chunks = []
    inference = time.monotonic()
    with torch.inference_mode(), patch.object(VibeVoiceTokenizerEncoderOutput, "sample", sampled), \
            patch.object(model.model.semantic_tokenizer, "encode", semantic), patch.object(tokenizer, "decode", decode):
        for current_chunk in range(2):
            window = np.zeros(CHUNK + LOOKAHEAD, dtype=np.float32)
            source = audio[current_chunk * CHUNK:current_chunk * CHUNK + len(window)]
            window[:len(source)] = source
            features = model.encode_speech(torch.from_numpy(window).to("cuda").unsqueeze(0))
            array(f"chunk{current_chunk}-acoustic", samples[-1])
            array(f"chunk{current_chunk}-semantic", means[-1])
            array(f"chunk{current_chunk}-projected", features.detach().float().cpu().contiguous().numpy())
            before = time.monotonic()
            text, state = model.streaming_generate_step(features, state, tokenizer, max_new_tokens=args.max_new, temperature=0)
            torch.cuda.synchronize()
            chunks.append(dict(index=current_chunk, text=text, ids=list(current_ids),
                               cached_tokens=int(state["past_key_values"].get_seq_length()),
                               decode_seconds=time.monotonic() - before))
    array("noise", np.concatenate(noises, axis=1))
    result = dict(source_revision=SOURCE, checkpoint_revision=CHECKPOINT, model=str(args.model),
                  seed=args.seed, normalized_audio=False, dtype="bfloat16", attention="eager",
                  source_module_sha256=sha(inspect.getsourcefile(VibeVoiceASRForConditionalGeneration)),
                  sampler_module_sha256=sha(inspect.getsourcefile(VibeVoiceTokenizerEncoderOutput)),
                  tokenizer_sha256=sha(args.model / "tokenizer.json"), source_audio=metadata,
                  arrays=receipts, chunks=chunks, prompt_cached_tokens=prompt_cached_tokens,
                  max_new_tokens_per_chunk=args.max_new, load_seconds=load_seconds,
                  inference_seconds=time.monotonic() - inference,
                  peak_allocated_bytes=torch.cuda.max_memory_allocated(), argv=sys.argv,
                  torch=torch.__version__, torch_git=torch.version.git_version,
                  device=torch.cuda.get_device_name(), unexpected_keys=len(loading.get("unexpected_keys", [])),
                  sigma_distribution="fresh signedN(0,fix_std/.8=.625) scalar each window times independent per-latent normal")
    with (args.out / "result.json").open("x") as out:
        json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")
    print(args.out / "result.json")


if __name__ == "__main__":
    main()
