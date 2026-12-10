#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Official-code Torch reference for REAX 1.4's Utopia part from its plain BF16 checkpoint (Q1, T1 attempt).

Thin adapter over the machinery of karpo_reference.py (G1k): the released KarpoGemmaBackend (the registry's
karpo-decision-31b backend, which serves part-utopia in the release) with only `_load_backbone` replaced.
gemma_reference.py's own loader uses Gemma4TextModel.from_pretrained(device_map=...), which aborted twice at the
10 GiB MemAvailable guard (G1, exit 75). This loader builds the model on `meta` in BF16, allocates it on the run
device (`to_empty`), runs the model's own `_init_weights` (non-persistent buffers), and assigns the checkpoint
tensors one at a time (`language_model.` prefix stripped; vision tower and embedder not loaded), dropping each
shard's page cache after its tensors are copied. The 10 GiB guard is unchanged (--min-avail-gib 10). Every
text parameter must be copied; anything unloaded is an error. SDPA: heads wider than 256 use the MATH backend
(same fix as karpo_reference.py; measured correct to one BF16 ulp).

Requests, records, traces, --resume and the .meta.json are those of gemma_reference.py (shared harness).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
PREFIX = "language_model."
HIDE = ("HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES")
SCHEMA = "reax-utopia-bf16-reference-v1"


def make_backend_class(K):
    from engine.backends.karpo_gemma import KarpoGemmaBackend

    class UtopiaBf16ReferenceBackend(KarpoGemmaBackend):
        def _load_backbone(self, attn):
            import torch
            from safetensors import safe_open
            from transformers import AutoConfig
            from transformers.models.gemma4.modeling_gemma4 import Gemma4TextModel
            text_cfg = AutoConfig.from_pretrained(str(self.dir)).get_text_config()
            if text_cfg.hidden_size_per_layer_input or text_cfg.num_kv_shared_layers or getattr(text_cfg, "enable_moe_block", False):
                raise ValueError("per-layer embeddings, shared key-value layers and expert blocks are not supported")
            dev, t0 = self.device, time.perf_counter()
            base_alloc, anon_before, sampler = 0, K.proc_status_bytes("RssAnon"), K.AnonSampler()
            if dev.type == "cuda":
                torch.cuda.init()
                torch.cuda.reset_peak_memory_stats(dev)
                base_alloc = torch.cuda.memory_allocated(dev)
            with torch.device("meta"):
                model = Gemma4TextModel._from_config(text_cfg, dtype=self.dtype, attn_implementation=attn)
            model.to_empty(device=dev)
            index = json.loads((self.dir / "model.safetensors.index.json").read_text())["weight_map"]
            by_file = {}
            for key, fn in index.items():
                if key.startswith(PREFIX):
                    by_file.setdefault(fn, []).append(key)
            loaded, largest = set(), 0
            with torch.no_grad():
                model.initialize_weights()
                targets = dict(model.named_parameters())
                targets.update(dict(model.named_buffers()))
                for fn in sorted(by_file):
                    with safe_open(str(self.dir / fn), framework="pt", device="cpu") as f:
                        for key in sorted(by_file[fn]):
                            name = key[len(PREFIX):]
                            if name not in targets:
                                raise ValueError(f"checkpoint tensor {key} has no target in Gemma4TextModel")
                            t = f.get_tensor(key)
                            if tuple(t.shape) != tuple(targets[name].shape) or t.dtype != targets[name].dtype:
                                raise ValueError(f"{key}: {tuple(t.shape)} {t.dtype} vs model {tuple(targets[name].shape)} {targets[name].dtype}")
                            targets[name].copy_(t)
                            loaded.add(name)
                            largest = max(largest, t.numel() * t.element_size())
                            del t
                    K.drop_cache(self.dir / fn)
            persistent = set(model.state_dict())
            if persistent - loaded:
                raise ValueError(f"text weights missing from the checkpoint: {sorted(persistent - loaded)[:5]}")
            model = model.eval().requires_grad_(False)
            if dev.type == "cuda":
                torch.cuda.synchronize(dev)
            anon_peak, anon_after = sampler.stop(), K.proc_status_bytes("RssAnon")
            rec = {"build_and_copy_s": round(time.perf_counter() - t0, 2), "tensors_copied": len(loaded),
                   "parameter_bytes": sum(p.numel() * p.element_size() for p in model.parameters()),
                   "largest_checkpoint_tensor_bytes": largest, "host_rss_anon_before_load": anon_before,
                   "host_rss_anon_after_load": anon_after, "host_rss_anon_peak_during_load": anon_peak,
                   "host_rss_anon_peak_minus_after": anon_peak - anon_after,
                   "host_peak_within_one_tensor": anon_peak - anon_after <= largest}
            if dev.type == "cuda":
                rec.update(cuda_allocated_after_load=torch.cuda.memory_allocated(dev) - base_alloc,
                           cuda_peak_during_load=torch.cuda.max_memory_allocated(dev) - base_alloc)
            self.load_record = rec
            return model

    return UtopiaBf16ReferenceBackend


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-gpu", action="store_true", required=True)
    p.add_argument("--release", type=Path, required=True)
    p.add_argument("--transformers-source", type=Path, required=True)
    p.add_argument("--source-manifest", type=Path, default=HERE / "karpo_reference_sources.json")
    p.add_argument("--part", default="part-utopia")
    p.add_argument("--part-name", default="utopia")
    p.add_argument("--requests", type=Path, action="append", required=True)
    p.add_argument("--trace-requests", default="")
    p.add_argument("--trace-flagged", action="store_true")
    p.add_argument("--official", type=Path)
    p.add_argument("--trace-dir", type=Path)
    p.add_argument("--limit", type=int)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--min-avail-gib", type=float, default=10.0)
    p.add_argument("--threads", type=int, default=4)
    a = p.parse_args()

    sys.path.insert(0, str(HERE))
    import gemma_reference as G
    import karpo_reference as K
    if socket.gethostname() != "strix-coordinator":
        p.error("--run-gpu must run on strix-coordinator")
    if not Path("/dev/kfd").exists():
        p.error("use runtime-test --allow-gpu with the selected render node")
    for k in HIDE:
        os.environ.pop(k, None)
    pins = json.loads(a.source_manifest.read_text())
    pinned = G.verify_pins(pins, a.release, a.transformers_source)
    trace_ids = set()
    if a.trace_requests:
        text = Path(a.trace_requests[1:]).read_text().split() if a.trace_requests.startswith("@") else a.trace_requests.split(",")
        trace_ids = {t.strip() for t in text if t.strip()}
    requests = G.load_requests(a.requests, a.part_name)
    if a.official:
        official = G.load_official(a.official, a.part_name)
        for r in requests:
            if r["official_tokens"] is None:
                r["official_tokens"] = official.get(r["id"])
    if a.trace_flagged:
        trace_ids |= {r["id"] for r in requests if r["trace"]}
    if trace_ids and not a.trace_dir:
        p.error("tracing needs --trace-dir")
    if a.limit:
        requests = requests[:a.limit]
    unknown = trace_ids - {r["id"] for r in requests}
    if unknown:
        p.error(f"trace ids not among the requests: {sorted(unknown)[:5]}")

    sys.path[:0] = [str(a.transformers_source.resolve()), str(a.release / "engine"), str(K.TOOLS)]
    import torch
    import transformers
    if transformers.__version__ != "5.17.0":
        raise SystemExit(f"Transformers {transformers.__version__}: the pinned 5.17.0 overlay was not selected")
    torch.set_num_threads(a.threads)
    from torch.nn.attention import sdpa_kernel, SDPBackend
    _sdpa = torch.nn.functional.scaled_dot_product_attention

    def _sdpa_wide_math(q, k, v, *args, **kw):
        if q.shape[-1] > 256:
            with sdpa_kernel(SDPBackend.MATH):
                return _sdpa(q, k, v, *args, **kw)
        return _sdpa(q, k, v, *args, **kw)
    torch.nn.functional.scaled_dot_product_attention = _sdpa_wide_math
    if not getattr(torch.version, "hip", None) or not torch.cuda.is_available():
        raise SystemExit("expected ROCm Torch with a visible GPU")
    meta = {"schema": SCHEMA, "harness": "gemma_reference.py run_requests/Tracer (shared)",
            "reax_engine_revision": pins["reax_engine_revision"], "release_revision": pins["release_revision"],
            "script_sha256": G.sha(__file__), "harness_sha256": G.sha(HERE / "gemma_reference.py"),
            "pinned_files_verified": pinned, "part": a.part, "part_name": a.part_name, "label": "utopia-bf16",
            "precision": "BF16 weights from the plain part-utopia checkpoint, BF16 activations",
            "sdpa_head_dim_gt_256_backend": "MATH", "transformers": transformers.__version__, "torch": torch.__version__,
            "torch_hip": getattr(torch.version, "hip", None), "python": platform.python_version(),
            "requests": len(requests), "host": socket.gethostname(), "mode": "gpu", "device": "cuda:0", "argv": sys.argv[1:],
            "min_avail_gib": a.min_avail_gib}
    Backend = make_backend_class(K)
    watcher = G.watch_memory(a.min_avail_gib)
    started = time.perf_counter()
    backend = Backend(a.release / a.part, name="karpo-decision-31b", device="cuda:0", dtype="bf16", attn="sdpa")
    watcher.set()
    meta.update({"load_seconds": round(time.perf_counter() - started, 1), "load": backend.load_record,
                 "mem_available_gib_after_load": round(G.meminfo_gib(), 1), "max_batch_tokens": backend.max_batch_tokens,
                 "max_batch_items": backend.max_batch_items, "max_input_tokens": backend.max_input_tokens,
                 "cuda_peak_allocated_after_load": torch.cuda.max_memory_allocated()})
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    K.patch_harness_single_question_traces(G)
    t = time.perf_counter()
    n = G.run_requests(backend, requests, a.output, trace_ids, a.trace_dir, a.resume, a.part_name)
    meta.update({"answered": n, "run_seconds": round(time.perf_counter() - t, 1),
                 "cuda_peak_allocated_total": torch.cuda.max_memory_allocated()})
    a.output.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps({"answered": n, "output": str(a.output), "sha256": G.sha(a.output), "label": "utopia-bf16", "gpu_used": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
