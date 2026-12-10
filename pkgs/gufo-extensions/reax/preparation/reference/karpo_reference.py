#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Official-code Torch reference for REAX 1.4's Karpo part, from the RELEASED NVFP4 checkpoint.

Labelled W4A16 by default: the released KarpoGemmaBackend (reaxlabs/reax-engine@2cccfee6,
engine/backends/karpo_gemma.py, kernel "reference": padded batches, dense per-layer-type masks,
Transformers Gemma4TextModel with SDPA, BF16; the registry's karpo-decision-31b reference backend)
whose 410 decoder projections hold the NVFP4 weights of decisionmodels/REAX-1.4@5fe7ccea part-karpo
decoded by the upstream code (engine/nv4_ct.py Nvfp4Linear.dequant) and rounded once to BF16 -
bit-identical to the native GGUF (evidence/gpu/o2-karpo-converter-equivalence.json). It NEVER
substitutes the original BF16 Karpo checkpoint (MachinePulseAI/karpo-decision-31B).

Loading reproduces the release's own standalone-NVFP4 loader (engine/backends/karpo_packed.py
load_text_cpu: Gemma4TextModel from part-karpo, key prefix `model.language_model.` stripped,
quantization_config removed, every non-projection text tensor from the checkpoint, only the 410
projection weights missing) without from_pretrained(device_map=...), which requires `accelerate`
(absent from the compute Torch closure): the model is built on meta with the load dtype, allocated on
the run device, initialised by its own _init_weights (non-persistent buffers), and every checkpoint
text tensor is copied bit for bit. Each projection is then decoded per tensor (row chunks) on that
device and copied into its parameter in place: no 62 GB export, no host copy of the dense weights;
peak = weights + one decode chunk. --weights-manifest checks every decoded tensor's BF16 SHA256 against the
CPU equivalence receipt.

--activation nvfp4 emulates the release's W4A4 activation ROUNDING (static calibrated global scale
g = 1/input_global_scale, dynamic per-16 E4M3 block scales, E2M1 round-to-nearest-even; see
karpo_reference.md) with tools/nvfp4_torch_emulation.py, which must first reproduce the 32 static
goldens on the run device. --a4-gemm bf16 (default): dequantized activation rounded to BF16 x BF16
W4A16 weight; fp32: (E2M1*s8) x BF16 weight in F32, times g, one BF16 rounding (upstream
bench/nv4_check.py's own emulation, up to the weight's BF16 rounding). Not the Blackwell FP4 MMA:
outputs are labelled "W4A4-emulated (activation rounding only)".

Request files, per-request records, traces, --resume and the .meta.json are those of the Utopia
harness gemma_reference.py (same directory; its functions are reused, not copied): records
{id, part, tokens, items, probabilities, options, answers, official_tokens, wall_s, trace}.

Modes: --run-gpu (G1/O6 GPU jobs inside the lock, runtime-test --allow-gpu), --cpu-dry-run (GPUs
hidden; first --dry-layers decoder layers only, the full load/decode/forward/trace path),
--encode-only (delegates to gemma_reference.py --encode-only on part-karpo: tokens, no weights).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "tools"
PREFIX = "model.language_model."
HIDE = ("HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES")
SCHEMA = "reax-karpo-nvfp4-reference-v1"


def drop_cache(path):
    try:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
    except OSError:
        pass


def proc_status_bytes(field):
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith(field + ":"):
                return int(line.split()[1]) * 1024
    return 0


class AnonSampler:
    """Peak of this process's anonymous resident memory (RssAnon: tensors in host RAM, not page-cache/mmap pages),
    sampled every 20 ms while the model loads."""

    def __init__(self):
        import threading
        self.peak, self._stop = proc_status_bytes("RssAnon"), threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.wait(0.02):
            self.peak = max(self.peak, proc_status_bytes("RssAnon"))

    def stop(self):
        self._stop.set()
        self._thread.join()
        self.peak = max(self.peak, proc_status_bytes("RssAnon"))
        return self.peak


def decode_transient_bound(rows, k):
    """Upper bound of one decode chunk's temporaries in Nvfp4Linear.dequant: codes and codes & 7 as int64 (16), the
    sign mask and select (5), E2M1 values, product and scaled F32 (12), BF16 copy (2), plus packed/scale buffers."""
    return rows * k * (16 + 5 + 12 + 2) + rows * (k // 2 + k // 16) * 3


def decode_into(torch, nv4_ct, ckpt, base, weight, rows, hashed):
    """Upstream decode (engine/nv4_ct.py Nvfp4Linear(...).dequant(), the release's own load-time check) of one projection
    into `weight` (BF16 parameter on its device), row chunk by row chunk. Returns the SHA256 of the BF16 bytes or None."""
    packed = ckpt.get(base + "weight_packed")
    scale = ckpt.get(base + "weight_scale")
    wgs = ckpt.get(base + "weight_global_scale")
    igs = ckpt.get(base + "input_global_scale")
    n, k2 = packed.shape
    if tuple(weight.shape) != (n, 2 * k2) or weight.dtype != torch.bfloat16:
        raise ValueError(f"{base}: parameter {tuple(weight.shape)} {weight.dtype} vs packed {(n, k2)}")
    h = hashlib.sha256() if hashed else None
    for r0 in range(0, n, rows):
        r1 = min(n, r0 + rows)
        lin = nv4_ct.Nvfp4Linear(packed[r0:r1], scale[r0:r1], wgs, igs, weight.device)
        chunk = lin.dequant().to(torch.bfloat16)
        weight[r0:r1].copy_(chunk)
        if h is not None:
            h.update(chunk.view(torch.int16).cpu().numpy().tobytes())
        del lin, chunk
    for suffix in ("weight_packed", "weight_scale"):          # 20 GB of NFS pages: do not keep them in the host cache
        drop_cache(ckpt.root / ckpt.where[base + suffix])
    return h.hexdigest() if h is not None else None


def make_backend_class(torch, nv4_ct, opts):
    """The released KarpoGemmaBackend; only _load_backbone differs (NVFP4 checkpoint decoded to W4A16 BF16)."""
    from engine.backends.karpo_gemma import KarpoGemmaBackend
    from engine.nv4_ct import CtCheckpoint

    class KarpoNvfp4ReferenceBackend(KarpoGemmaBackend):
        def _load_backbone(self, attn):
            from transformers import AutoConfig
            from transformers.models.gemma4.modeling_gemma4 import Gemma4TextModel
            text_cfg = AutoConfig.from_pretrained(str(self.dir)).get_text_config()
            if text_cfg.hidden_size_per_layer_input or text_cfg.num_kv_shared_layers or getattr(text_cfg, "enable_moe_block", False):
                raise ValueError("per-layer embeddings, shared key-value layers and expert blocks are not supported")
            if hasattr(text_cfg, "quantization_config"):      # karpo_packed.load_text_cpu: transformers must not quantize
                delattr(text_cfg, "quantization_config")
            layers_total = int(text_cfg.num_hidden_layers)
            if opts["dry_layers"]:                            # CPU dry run: the first N decoder layers only
                text_cfg.num_hidden_layers = opts["dry_layers"]
                text_cfg.layer_types = list(text_cfg.layer_types)[:opts["dry_layers"]]
            ckpt = CtCheckpoint(self.dir)                     # validates the released W4A4 scheme (nv4_ct.py lines 101-108)
            dev = self.device
            t0 = time.perf_counter()
            base_alloc = 0
            anon_before = proc_status_bytes("RssAnon")
            sampler = AnonSampler()
            if dev.type == "cuda":
                torch.cuda.init()            # reset_peak_memory_stats does not lazy-init: "Invalid device argument" otherwise
                torch.cuda.reset_peak_memory_stats(dev)
                base_alloc = torch.cuda.memory_allocated(dev)
            # from_pretrained(device_map=...) needs `accelerate`, which the compute Torch closure lacks (ValueError in
            # transformers.integrations.accelerate.check_and_set_device_map). Same result without it: build on meta in the
            # load dtype (_from_config = from_pretrained's init contexts), allocate on the device, run the model's own
            # _init_weights (non-persistent buffers: per-layer-type inv_freq computed on the CPU and copied, embed_scale),
            # then copy every checkpoint text tensor bit for bit and decode the projections. No host copy of the model.
            with torch.device("meta"):
                model = Gemma4TextModel._from_config(text_cfg, dtype=self.dtype, attn_implementation=attn)
            model.to_empty(device=dev)
            with torch.no_grad():
                model.initialize_weights()
                targets = dict(model.named_parameters())
                targets.update(dict(model.named_buffers()))
                quant = ("weight_packed", "weight_scale", "weight_global_scale", "input_global_scale")
                loaded, skipped_layers, casts, largest = set(), 0, [], 0
                for key in sorted(ckpt.where):
                    if not key.startswith(PREFIX) or key.rsplit(".", 1)[-1] in quant:
                        continue
                    name = key[len(PREFIX):]
                    if name not in targets:
                        if name.startswith("layers.") and int(name.split(".")[1]) >= text_cfg.num_hidden_layers:
                            skipped_layers += 1            # --cpu-dry-run: layers not built
                            continue
                        raise ValueError(f"checkpoint tensor {key} has no target in Gemma4TextModel")
                    t, target = ckpt.get(key), targets[name]
                    if tuple(t.shape) != tuple(target.shape):
                        raise ValueError(f"{key}: shape {tuple(t.shape)} vs model {tuple(target.shape)}")
                    if t.dtype != target.dtype:
                        casts.append(f"{name}: {t.dtype}->{target.dtype}")
                    target.copy_(t)
                    loaded.add(name)
                    largest = max(largest, t.numel() * t.element_size())
                    del t
            for fn in sorted(set(ckpt.where.values())):
                drop_cache(ckpt.root / fn)
            persistent = set(model.state_dict())
            expect = {f"layers.{i}.{p}.{n}.weight" for i in range(text_cfg.num_hidden_layers)
                      for p, names in (("self_attn", ("q_proj", "k_proj", "v_proj", "o_proj")), ("mlp", ("gate_proj", "up_proj", "down_proj")))
                      for n in names if ckpt.has(f"{PREFIX}layers.{i}.{p}.{n}.weight_packed")}
            missing = persistent - loaded
            if missing != expect:
                raise ValueError(f"unloaded state is not exactly the NVFP4 projections: extra {sorted(missing - expect)[:5]}, "
                                 f"absent {sorted(expect - missing)[:5]}")
            load_info = {"checkpoint_tensors_copied": len(loaded), "checkpoint_tensors_skipped_layers": skipped_layers,
                         "dtype_casts": casts, "projections_to_decode": len(expect),
                         "non_persistent_buffers": sorted(set(targets) - persistent)}
            model = model.eval().requires_grad_(False)
            t_from = time.perf_counter()
            manifest = opts["weights_manifest"]
            decoded, verified, scales = 0, 0, {}
            for i, layer in enumerate(model.layers):
                for pname, parent in (("self_attn", layer.self_attn), ("mlp", layer.mlp)):
                    for name in ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"):
                        lin = getattr(parent, name, None)
                        base = f"{PREFIX}layers.{i}.{pname}.{name}."
                        if lin is None or not ckpt.has(base + "weight_packed"):
                            continue
                        digest = decode_into(torch, nv4_ct, ckpt, base, lin.weight, opts["chunk_rows"], manifest is not None)
                        if manifest is not None:
                            want = manifest.get(base + "weight_packed")
                            if digest != want:
                                raise SystemExit(f"{base}: decoded BF16 SHA256 {digest} != manifest {want} (decoded on {dev})")
                            verified += 1
                        lin.reax_input_global_scale = ckpt.get(base + "input_global_scale").float().reshape(())
                        scales[f"{i}.{pname}.{name}"] = float(lin.reax_input_global_scale)
                        decoded += 1
            if dev.type == "cuda":
                torch.cuda.synchronize(dev)
            anon_peak, anon_after = sampler.stop(), proc_status_bytes("RssAnon")
            rec = {"build_and_copy_s": round(t_from - t0, 2), "decode_s": round(time.perf_counter() - t_from, 2), **load_info,
                   "projections_decoded": decoded, "projections_sha256_verified": verified,
                   "decode_device": str(dev), "decode_chunk_rows": opts["chunk_rows"],
                   "layers_loaded": int(text_cfg.num_hidden_layers), "layers_total": layers_total,
                   "parameter_bytes": sum(p.numel() * p.element_size() for p in model.parameters()),
                   "decode_chunk_transient_bound_bytes": decode_transient_bound(opts["chunk_rows"], int(text_cfg.intermediate_size)),
                   "largest_checkpoint_tensor_bytes": largest,
                   "host_rss_anon_before_load": anon_before, "host_rss_anon_after_load": anon_after,
                   "host_rss_anon_peak_during_load": anon_peak, "host_rss_anon_peak_minus_after": anon_peak - anon_after}
            # memory plan: peak <= weights + one tensor (the larger of one checkpoint tensor read and one decode chunk)
            one_tensor = max(largest, rec["decode_chunk_transient_bound_bytes"])
            rec["one_tensor_bound_bytes"] = one_tensor
            if dev.type == "cpu":
                rec["host_peak_within_weights_plus_one_tensor"] = anon_peak - anon_after <= one_tensor
            if dev.type == "cuda":
                peak = torch.cuda.max_memory_allocated(dev) - base_alloc
                after = torch.cuda.memory_allocated(dev) - base_alloc
                rec.update(cuda_allocated_after_load=after, cuda_peak_during_load=peak, cuda_peak_minus_after=peak - after,
                           peak_within_weights_plus_one_chunk=(peak - after) <= rec["decode_chunk_transient_bound_bytes"],
                           host_peak_minus_after_within_one_tensor=anon_peak - anon_after <= one_tensor)
            self.load_record, self.input_global_scales = rec, scales
            return model

    return KarpoNvfp4ReferenceBackend


def install_activation_nvfp4(torch, model, emu, quantizer, gemm):
    """Replace each NVFP4 projection's forward: input quantized as the release does, then the chosen GEMM."""
    import types
    import torch.nn.functional as F
    count = 0
    for mod in model.modules():
        if not hasattr(mod, "reax_input_global_scale"):
            continue
        mod.reax_g = emu.global_reciprocal(torch, mod.reax_input_global_scale).to(mod.weight.device)

        def forward(self, x, _gemm=gemm):
            shape = x.shape
            r = quantizer.quantize(x.reshape(-1, shape[-1]), self.reax_g)
            if _gemm == "bf16":
                y = F.linear(r["dequant"].to(x.dtype), self.weight)
            else:
                y = (F.linear(r["unscaled"], self.weight.float()) * self.reax_g).to(x.dtype)
            return y.reshape(*shape[:-1], self.weight.shape[0])

        mod.forward = types.MethodType(forward, mod)
        count += 1
    return count


def patch_harness_single_question_traces(G):
    """KarpoGemmaBackend.encode lays out a single-question request under the key "q" (engine/backends/karpo_gemma.py
    line 125), so the shared harness's trace records carry "q" instead of the request's question id and its trace writer
    raises KeyError: 'q'. Remap "q" to the only question id (no numerical effect; multi-question layouts use the real ids)."""
    current = {}
    plan_request, Tracer = G.plan_request, G.Tracer

    def plan(backend, request):
        current["questions"] = request["questions"]
        return plan_request(backend, request)

    class SingleQuestionTracer(Tracer):
        def finish(self):
            records = super().finish()
            qs = current.get("questions") or {}
            if len(qs) == 1:
                (qid,) = qs
                for r in records:
                    r["keys"] = [qid if k == "q" else k for k in r["keys"]]
            return records

    G.plan_request, G.Tracer = plan, SingleQuestionTracer


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-gpu", action="store_true", help="GPU job (inside the GPU lock, runtime-test --allow-gpu)")
    mode.add_argument("--cpu-dry-run", action="store_true", help="GPUs hidden; first --dry-layers layers; full code path")
    mode.add_argument("--encode-only", action="store_true", help="tokens only (gemma_reference.py --encode-only on part-karpo)")
    p.add_argument("--release", type=Path, required=True)
    p.add_argument("--transformers-source", type=Path, required=True)
    p.add_argument("--source-manifest", type=Path, default=HERE / "karpo_reference_sources.json")
    p.add_argument("--part", default="part-karpo")
    p.add_argument("--part-name", default="karpo")
    p.add_argument("--requests", type=Path, action="append", default=[])
    p.add_argument("--request", type=Path)
    p.add_argument("--trace-requests", default="", help="comma-separated request ids (or @file)")
    p.add_argument("--trace-flagged", action="store_true", help='also trace every request row with "trace": true')
    p.add_argument("--official", type=Path, help="official-reference JSONL (id, parts.<part>.tokens)")
    p.add_argument("--trace-dir", type=Path)
    p.add_argument("--limit", type=int)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--min-avail-gib", type=float, default=10.0, help="abort (exit 75) if MemAvailable drops below this while loading")
    p.add_argument("--activation", choices=("bf16", "nvfp4"), default="bf16", help="bf16 = W4A16; nvfp4 = W4A4 rounding emulation")
    p.add_argument("--a4-gemm", choices=("bf16", "fp32"), default="bf16")
    p.add_argument("--weights-manifest", type=Path, help="o2 equivalence receipt with per-projection BF16 SHA256")
    p.add_argument("--goldens", type=Path, default=HERE.parent / "nvfp4" / "tests" / "static-goldens.json")
    p.add_argument("--chunk-rows", type=int, default=1024)
    p.add_argument("--dry-layers", type=int, default=6, help="--cpu-dry-run: decoder layers (6 = five sliding + one global)")
    p.add_argument("--threads", type=int, default=4)
    a = p.parse_args()

    sys.path.insert(0, str(HERE))
    import gemma_reference as G                       # the Utopia harness: same requests, records, traces, meta
    if a.encode_only:
        argv = [sys.argv[0], "--encode-only", "--release", str(a.release), "--transformers-source", str(a.transformers_source),
                "--part", a.part, "--part-name", a.part_name, "--output", str(a.output)]
        argv += [x for r in a.requests for x in ("--requests", str(r))] + (["--request", str(a.request)] if a.request else [])
        argv += (["--official", str(a.official)] if a.official else []) + (["--limit", str(a.limit)] if a.limit else [])
        sys.argv = argv
        return G.main()
    if a.run_gpu:
        if socket.gethostname() != "strix-coordinator":
            p.error("--run-gpu must run on strix-coordinator")
        if not Path("/dev/kfd").exists():
            p.error("use runtime-test --allow-gpu with the selected render node")
        for k in HIDE:                       # compute_python hides GPUs; only this explicit GPU job unhides them
            os.environ.pop(k, None)
    elif any(os.environ.get(k) != "" for k in HIDE):
        p.error("--cpu-dry-run requires the GPU-hiding variables set empty (use compute_python.py)")
    if not 1 <= a.threads <= 8:
        p.error("--threads must be 1..8")
    paths = list(a.requests) + ([a.request] if a.request else [])
    if not paths:
        p.error("give --requests (or --request)")
    pins = json.loads(a.source_manifest.read_text())
    pinned = G.verify_pins(pins, a.release, a.transformers_source)
    trace_ids = set()
    if a.trace_requests:
        text = Path(a.trace_requests[1:]).read_text().split() if a.trace_requests.startswith("@") else a.trace_requests.split(",")
        trace_ids = {t.strip() for t in text if t.strip()}
    requests = G.load_requests(paths, a.part_name)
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

    sys.path[:0] = [str(a.transformers_source.resolve()), str(a.release / "engine"), str(TOOLS)]
    import torch
    import transformers
    if transformers.__version__ != "5.17.0":
        raise SystemExit(f"Transformers {transformers.__version__}: the pinned 5.17.0 overlay was not selected")
    torch.set_num_threads(a.threads)
    if a.run_gpu:
        # ROCm gfx1151: the default SDPA dispatch picks the memory-efficient kernel for the 512-wide global-attention heads
        # (hipErrorProfilerNotInitialized, measured G1k 2026-12-10; flash has no kernel). The MATH backend is correct there
        # (max |err| 0.0156 = one BF16 ulp vs an FP64 reference). Heads of width <= 256 keep the default dispatch.
        from torch.nn.attention import sdpa_kernel, SDPBackend
        _sdpa = torch.nn.functional.scaled_dot_product_attention

        def _sdpa_wide_math(q, k, v, *args, **kw):
            if q.shape[-1] > 256:
                with sdpa_kernel(SDPBackend.MATH):
                    return _sdpa(q, k, v, *args, **kw)
            return _sdpa(q, k, v, *args, **kw)
        torch.nn.functional.scaled_dot_product_attention = _sdpa_wide_math
    from engine import nv4_ct
    import nvfp4_torch_emulation as emu
    device = "cuda:0" if a.run_gpu else "cpu"
    if a.run_gpu and (not getattr(torch.version, "hip", None) or not torch.cuda.is_available()):
        raise SystemExit("expected ROCm Torch with a visible GPU")
    if not a.run_gpu:
        if torch.cuda.is_available():
            raise SystemExit("GPU visible in --cpu-dry-run")
        torch.cuda.synchronize = lambda *args, **kw: None   # the shared run loop synchronizes; nothing to wait for on CPU
    label = "w4a16" if a.activation == "bf16" else f"w4a4emu-{a.a4_gemm}"
    meta = {"schema": SCHEMA, "harness": "gemma_reference.py run_requests/Tracer (shared with Utopia)",
            "reax_engine_revision": pins["reax_engine_revision"], "release_revision": pins["release_revision"],
            "source_manifest_sha256": G.sha(a.source_manifest), "script_sha256": G.sha(__file__),
            "harness_sha256": G.sha(HERE / "gemma_reference.py"), "emulation_sha256": G.sha(TOOLS / "nvfp4_torch_emulation.py"),
            "pinned_files_verified": pinned, "part": a.part, "part_name": a.part_name, "label": label,
            "precision": ("W4A16: released NVFP4 weights decoded to BF16, BF16 activations" if a.activation == "bf16"
                          else f"W4A4-emulated (activation rounding only), GEMM {a.a4_gemm}"),
            "not_original_bf16_karpo": True,
            "sdpa_head_dim_gt_256_backend": "MATH" if a.run_gpu else "default",
            "backend": "KarpoGemmaBackend kernel=reference dtype=bf16 attn=sdpa (registry karpo-decision-31b), NVFP4 weights",
            "transformers": transformers.__version__, "torch": torch.__version__, "torch_hip": getattr(torch.version, "hip", None),
            "python": platform.python_version(), "requests": len(requests), "host": socket.gethostname(),
            "mode": "gpu" if a.run_gpu else "cpu-dry-run", "device": device, "argv": sys.argv[1:]}
    if a.activation == "nvfp4":
        meta["activation_self_test"] = emu.self_test(torch, device, a.goldens)     # must pass on the run device
    manifest = None
    if a.weights_manifest:
        m = json.loads(a.weights_manifest.read_text())
        if m.get("status") != "passed":
            raise SystemExit(f"{a.weights_manifest}: equivalence status {m.get('status')}")
        manifest = {r["source"]: r.get("bf16_sha256") for r in m["tensors"]["projections"]}
        if len(manifest) != m["projections_total"] or not all(manifest.values()):
            raise SystemExit("weights manifest lacks a BF16 SHA256 for some projection")
        meta["weights_manifest"] = {"path": str(a.weights_manifest), "sha256": G.sha(a.weights_manifest)}
    opts = {"dry_layers": a.dry_layers if a.cpu_dry_run else 0, "chunk_rows": a.chunk_rows, "weights_manifest": manifest}
    Backend = make_backend_class(torch, nv4_ct, opts)
    watcher = G.watch_memory(a.min_avail_gib)
    started = time.perf_counter()
    backend = Backend(a.release / a.part, name="karpo-decision-31b", device=device, dtype="bf16", attn="sdpa")
    watcher.set()
    if a.activation == "nvfp4":
        backend.load_record["nvfp4_activation_projections"] = install_activation_nvfp4(
            torch, backend.model, emu, emu.Nvfp4ActivationQuantizer(torch, device), a.a4_gemm)
    meta.update({"load_seconds": round(time.perf_counter() - started, 1), "load": backend.load_record,
                 "mem_available_gib_after_load": round(G.meminfo_gib(), 1), "head_files": backend.head_files,
                 "max_batch_tokens": backend.max_batch_tokens, "max_batch_items": backend.max_batch_items,
                 "max_input_tokens": backend.max_input_tokens})
    if a.run_gpu:
        meta["cuda_peak_allocated_after_load"] = torch.cuda.max_memory_allocated()
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    patch_harness_single_question_traces(G)
    t = time.perf_counter()
    n = G.run_requests(backend, requests, a.output, trace_ids, a.trace_dir, a.resume, a.part_name)
    meta.update({"answered": n, "run_seconds": round(time.perf_counter() - t, 1)})
    if a.run_gpu:
        meta["cuda_peak_allocated_total"] = torch.cuda.max_memory_allocated()
    try:
        import resource
        meta["host_peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    except Exception:  # noqa: BLE001
        pass
    a.output.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps({"answered": n, "output": str(a.output), "sha256": G.sha(a.output), "label": label,
                      "gpu_used": bool(a.run_gpu), "development_reference_only": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
