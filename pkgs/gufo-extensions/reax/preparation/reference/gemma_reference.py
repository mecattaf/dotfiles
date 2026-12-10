#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Batch Gemma-4 (Utopia / Karpo-family) development oracle driven by the REAX release engine.

The part is built with the engine's own registry, exactly as reax14_parts
does for the "reference" kernel:
    registry.build('karpo-decision-31b', <release>/part-utopia, kernel='reference',
                   dtype='bf16', attn='sdpa', device='cuda:0')
and driven the way reax14_core drives a part: backend.encode_request(state,
questions) -> RequestPlan, backend.run(plan.items), plan.combine(results).
No production options (graphs, packed kernels, FP8 rowwise, host embedding) are
set and nothing runs in parallel. This implements no model math of its own.

Per request: per-question probabilities in option order, the engine's token
count, answers, and with --trace-requests ids the residual after each of the 60
Gemma4TextModel layers at every question's marker row, the final-norm hidden
state at the markers and the soft-capped 255 code logits (before temperature),
as .npy files.

Modes: --encode-only (CPU, tokenizer + layout + readout, stubbed backbone; no
weights) and --run-gpu (model loaded once on cuda:0, inside a job that already
holds the GPU lock). Request files are the same as for d3_reference.py; an
official token count is read from raw_output.parts.<--part-name>.tokens.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sys
import threading
import time
import types


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


def verify_pins(pins, release, transformers_source):
    n = 0
    for root, files in ((release, pins['release_files']), (transformers_source, pins['transformers_files'])):
        for relative, expected in files.items():
            if sha(root / relative) != expected:
                raise ValueError(f'pinned source mismatch: {root / relative}')
            n += 1
    return n


def meminfo_gib():
    with open('/proc/meminfo') as f:
        for line in f:
            if line.startswith('MemAvailable:'):
                return int(line.split()[1]) / 1048576
    return 0.0


def watch_memory(floor_gib):
    """Abort the process (exit 75) if MemAvailable falls below floor_gib while the model loads."""
    stop = threading.Event()

    def loop():
        while not stop.wait(0.5):
            avail = meminfo_gib()
            if avail < floor_gib:
                sys.stderr.write(f'MemAvailable {avail:.1f} GiB < {floor_gib} GiB during load: aborting\n')
                sys.stderr.flush()
                os._exit(75)
    threading.Thread(target=loop, daemon=True).start()
    return stop


def opener(path):
    return gzip.open(path, 'rt', encoding='utf-8') if str(path).endswith('.gz') else open(path, encoding='utf-8')


def load_official(path, part):
    """{id: official part tokens} from an official-reference JSONL (rows: id, parts.<part>.tokens)."""
    out = {}
    with opener(path) as f:
        for line in f:
            if line.strip():
                row = json.loads(line)
                parts = row.get('parts') or (row.get('raw_output') or {}).get('parts') or {}
                if isinstance(parts.get(part), dict):
                    out[str(row.get('id') or row.get('run_id'))] = parts[part].get('tokens')
    return out


def load_requests(paths, part_name):
    out, seen = [], set()

    def add(rid, state, questions, golden=None, official=None, flagged=False):
        if rid in seen:
            raise ValueError(f'duplicate request id {rid!r}')
        seen.add(rid)
        out.append({'id': rid, 'state': state, 'questions': questions, 'golden': golden, 'official_tokens': official, 'trace': flagged})
    for path in paths:
        path = Path(path)
        stem = path.name.split('.')[0]
        if path.suffix == '.jsonl' or path.suffixes[-2:] == ['.jsonl', '.gz']:
            with opener(path) as f:
                for number, line in enumerate(f):
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    body = row.get('payload') or row.get('request') or row
                    rid = str(row.get('id') or row.get('run_id') or f'{stem}:{number}')
                    parts = (row.get('raw_output') or {}).get('parts') or row.get('parts') or {}
                    official = parts[part_name].get('tokens') if isinstance(parts.get(part_name), dict) else None
                    add(rid, body['state'], body['questions'], None, official, bool(row.get('trace')))
        else:
            data = json.loads(path.read_text(encoding='utf-8'))
            if 'cases' in data:
                for case in data['cases']:
                    req = case['request']
                    add(f"{stem}:{case['id']}", req['state'], req['questions'], case.get('gemma_sequences'))
            else:
                add(stem, data['state'], data['questions'])
    return out


def build_backend(release, part_dir, encode_only, dtype, device):
    """registry.build('karpo-decision-31b', part_dir, kernel='reference', dtype, attn='sdpa', device).
    With encode_only the backbone loader is replaced by a stub that carries only the text config, so the engine's own
    constructor still resolves the head files, checks decision_config, builds the layout and loads the small readout."""
    sys.path.insert(0, str(release / 'engine'))
    from engine import registry
    if encode_only:
        from engine.backends import karpo_gemma

        def stub(self, attn):
            from transformers import AutoConfig
            return types.SimpleNamespace(config=AutoConfig.from_pretrained(str(self.dir)).get_text_config())
        karpo_gemma.KarpoGemmaBackend._load_backbone = stub
        return registry.build('karpo-decision-31b', str(part_dir), kernel='reference', dtype=dtype, attn='sdpa', device='cpu')
    return registry.build('karpo-decision-31b', str(part_dir), kernel='reference', dtype=dtype, attn='sdpa', device=device)


def plan_request(backend, request):
    """The reax14_core path for one request: encode_request -> items (+ combine)."""
    plan = backend.encode_request(request['state'], request['questions'])
    return plan, sum(int(e.n_tokens) for e in plan.items)


def check_golden(request, backend):
    """Gemma-side token identity with protocol goldens (input ids, positions, segments, markers per layout sequence)."""
    golden = request['golden']
    if not golden:
        return None
    seqs = backend.layout.plan({'state': request['state'], 'questions': request['questions']}, backend.max_input_tokens)
    problems = []
    if len(seqs) != len(golden):
        return [f'{len(seqs)} sequences != golden {len(golden)}']
    for i, (s, g) in enumerate(zip(seqs, golden)):
        for field, mine in (('input_ids', s.input_ids), ('positions', s.positions), ('segments', s.segments),
                            ('markers', s.markers), ('keys', s.keys), ('counts', s.counts)):
            if list(mine) != list(g[field]):
                problems.append(f'sequence {i}: {field} differs')
    return problems


class Tracer:
    """Hooks the backend's Gemma4TextModel layers; rows/columns come from the backend's own masks() call, which
    precedes each forward with the exact sequences that forward runs."""

    def __init__(self, backend):
        import torch
        self.torch, self.backend = torch, backend
        self.active = False
        self.layers = backend.model.layers
        self.depth = len(self.layers)
        self.records = []        # per forward: dict(keys, layers [M,depth,D], final [M,D], logits [M,255])
        self._cur = []
        original_masks, original_read = backend.masks, backend.read

        def masks(seqs, length):
            self._rows = torch.tensor([b for b, s in enumerate(seqs) for _ in s.markers], device=backend.device)
            self._cols = torch.tensor([m for s in seqs for m in s.markers], device=backend.device)
            self._keys = [k for s in seqs for k in s.keys]
            self._cur = []
            return original_masks(seqs, length)

        def read(hidden):
            out = original_read(hidden)
            if self.active:
                self.records.append({'keys': self._keys, 'layers': torch.stack(self._cur, 1), 'final': hidden.float().cpu(),
                                     'logits': out.float().cpu()})
            return out
        backend.masks, backend.read = masks, read
        for layer in self.layers:
            layer.register_forward_hook(self._hook)

    def _hook(self, module, args, output):
        if self.active:
            hidden = output[0] if isinstance(output, tuple) else output
            self._cur.append(hidden[self._rows, self._cols].float().cpu())

    def start(self):
        self.active, self.records = True, []

    def finish(self):
        self.active = False
        return self.records


def run_requests(backend, requests, out_path, trace_ids, trace_dir, resume, part_name):
    import numpy as np
    import torch
    done = set()
    if resume and out_path.exists():
        for line in out_path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                done.add(json.loads(line)['id'])
    tracer = Tracer(backend) if trace_ids else None
    answered = 0
    with out_path.open('a', encoding='utf-8') as out:
        for request in requests:
            if request['id'] in done:
                continue
            started = time.perf_counter()
            rec = {'id': request['id'], 'part': part_name}
            try:
                plan, tokens = plan_request(backend, request)
            except ValueError as exc:       # the engine's coverage rule: a part that refuses a request is unsupported
                rec.update({'unsupported': f'{type(exc).__name__}: {exc}', 'official_tokens': request['official_tokens']})
                out.write(json.dumps(rec, ensure_ascii=False) + '\n')
                out.flush()
                continue
            tracing = tracer is not None and request['id'] in trace_ids
            if tracing:
                tracer.start()
            results = backend.run(plan.items)
            torch.cuda.synchronize()
            probabilities = plan.combine(results)
            wall = time.perf_counter() - started
            rec.update({'tokens': tokens, 'items': len(plan.items), 'probabilities': probabilities,
                        'options': {k: backend.options(q) for k, q in request['questions'].items()},
                        'answers': {k: backend.answer(q, probabilities[k]) for k, q in request['questions'].items()},
                        'official_tokens': request['official_tokens'], 'wall_s': round(wall, 4)})
            if request['official_tokens'] is not None:
                rec['tokens_match_official'] = tokens == request['official_tokens']
            if tracing:
                safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', request['id'])[:120] + '-' + hashlib.sha256(request['id'].encode()).hexdigest()[:8]
                folder = Path(trace_dir) / safe
                folder.mkdir(parents=True, exist_ok=True)
                files, worst = {}, 0.0
                for record in tracer.finish():
                    for row, key in enumerate(record['keys']):
                        stem = f'{len(files):03d}'
                        qtype = request['questions'][key]['type']
                        count = len(probabilities[key])
                        logits = record['logits'][row]
                        again = (logits[:count] / backend.cfg['temperatures'][qtype]).softmax(-1).tolist()
                        worst = max(worst, max(abs(x - y) for x, y in zip(again, probabilities[key])))
                        np.save(folder / f'{stem}.layers.npy', record['layers'][row].numpy())
                        np.save(folder / f'{stem}.final.npy', record['final'][row].numpy())
                        np.save(folder / f'{stem}.logits255.npy', logits.numpy())
                        files[key] = {'layers': f'{safe}/{stem}.layers.npy', 'final': f'{safe}/{stem}.final.npy',
                                      'logits255': f'{safe}/{stem}.logits255.npy', 'layers_shape': list(record['layers'][row].shape)}
                rec['trace'] = {'files': files, 'max_abs_prob_rederivation_error': worst,
                                'logits_note': 'soft-capped (cap*tanh(x/cap)) code logits, before temperature'}
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            out.flush()
            answered += 1
    return answered


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--run-gpu', action='store_true')
    p.add_argument('--encode-only', action='store_true')
    p.add_argument('--release', type=Path, required=True)
    p.add_argument('--transformers-source', type=Path, required=True)
    p.add_argument('--source-manifest', type=Path, default=Path(__file__).with_name('reference-sources.json'))
    p.add_argument('--part', default='part-utopia', help='release part directory (default part-utopia)')
    p.add_argument('--part-name', default='utopia', help='name of the part in the published run (official token counts)')
    p.add_argument('--dtype', choices=('bf16', 'fp32'), default='bf16')
    p.add_argument('--requests', type=Path, action='append', default=[])
    p.add_argument('--request', type=Path)
    p.add_argument('--trace-requests', default='', help='comma-separated request ids (or @file)')
    p.add_argument('--trace-flagged', action='store_true', help='also trace every request row with "trace": true')
    p.add_argument('--official', type=Path, help='official-reference JSONL (id, parts.<part>.tokens) for token-count checks')
    p.add_argument('--trace-dir', type=Path)
    p.add_argument('--limit', type=int)
    p.add_argument('--resume', action='store_true')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--min-avail-gib', type=float, default=10.0, help='abort (exit 75) if MemAvailable drops below this while loading')
    a = p.parse_args()
    if a.run_gpu == a.encode_only:
        p.error('choose exactly one of --run-gpu and --encode-only')
    paths = list(a.requests) + ([a.request] if a.request else [])
    if not paths:
        p.error('give --requests (or --request)')
    pins = json.loads(a.source_manifest.read_text())
    pinned = verify_pins(pins, a.release, a.transformers_source)
    trace_ids = set()
    if a.trace_requests:
        text = Path(a.trace_requests[1:]).read_text().split() if a.trace_requests.startswith('@') else a.trace_requests.split(',')
        trace_ids = {t.strip() for t in text if t.strip()}
    requests = load_requests(paths, a.part_name)
    if a.official:
        official = load_official(a.official, a.part_name)
        for r in requests:
            if r['official_tokens'] is None:
                r['official_tokens'] = official.get(r['id'])
    if a.trace_flagged:
        trace_ids |= {r['id'] for r in requests if r['trace']}
    if trace_ids and not a.trace_dir:
        p.error('tracing needs --trace-dir')
    if a.limit:
        requests = requests[:a.limit]
    unknown = trace_ids - {r['id'] for r in requests}
    if unknown:
        p.error(f'trace ids not among the requests: {sorted(unknown)[:5]}')
    if a.run_gpu:
        if socket.gethostname() != 'strix-coordinator':
            p.error('must run on strix-coordinator')
        if not Path('/dev/kfd').exists():
            p.error('use runtime-test --allow-gpu with the selected render node')
        for key in ('HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES', 'CUDA_VISIBLE_DEVICES'):
            os.environ.pop(key, None)
    elif any(os.environ.get(k) != '' for k in ('HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES', 'CUDA_VISIBLE_DEVICES')):
        p.error('--encode-only requires the GPU-hiding variables to be set empty (use compute_python.py)')
    sys.path.insert(0, str(a.transformers_source.resolve()))
    import transformers
    if transformers.__version__ != '5.17.0':
        raise RuntimeError('wrong Transformers version')
    meta = {'schema': 'reax-upstream-gemma-reference-v1', 'reax_engine_revision': pins['reax_engine_revision'],
            'release_revision': pins['release_revision'], 'source_manifest_sha256': sha(a.source_manifest),
            'script_sha256': sha(__file__), 'pinned_files_verified': pinned, 'part': a.part, 'dtype': a.dtype,
            'registry_call': f"build('karpo-decision-31b', <release>/{a.part}, kernel='reference', dtype='{a.dtype}', attn='sdpa')",
            'transformers': transformers.__version__, 'requests': len(requests), 'host': socket.gethostname(),
            'mode': 'encode-only' if a.encode_only else 'gpu'}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    part_dir = a.release / a.part
    if a.encode_only:
        backend = build_backend(a.release, part_dir, True, a.dtype, 'cpu')
        bad, matched, mismatched = [], [], []
        with a.output.open('w', encoding='utf-8') as out:
            for request in requests:
                rec = {'id': request['id']}
                try:
                    plan, tokens = plan_request(backend, request)
                    rec.update({'tokens': tokens, 'items': len(plan.items),
                                'per_item_tokens': [int(e.n_tokens) for e in plan.items]})
                except ValueError as exc:
                    rec['unsupported'] = f'{type(exc).__name__}: {exc}'
                    tokens = None
                problems = check_golden(request, backend)
                if problems is not None:
                    rec['golden_problems'] = problems
                    if problems:
                        bad.append((request['id'], problems))
                if request['official_tokens'] is not None and tokens is not None:
                    rec['official_tokens'] = request['official_tokens']
                    rec['tokens_match_official'] = tokens == request['official_tokens']
                    (matched if rec['tokens_match_official'] else mismatched).append(request['id'])
                out.write(json.dumps(rec, ensure_ascii=False) + '\n')
        print(json.dumps({**meta, 'golden_checked': sum(1 for r in requests if r['golden']), 'golden_problems': bad,
                          'official_matched': len(matched), 'official_mismatch_count': len(mismatched),
                          'official_mismatched': mismatched[:20], 'gpu_used': False, 'weights_loaded': False,
                          'output': str(a.output)}))
        sys.exit(1 if bad else 0)
    import torch
    if not getattr(torch.version, 'hip', None):
        raise RuntimeError('expected ROCm Torch')
    torch.set_num_threads(4)
    watcher = watch_memory(a.min_avail_gib)
    started = time.perf_counter()
    backend = build_backend(a.release, part_dir, False, a.dtype, 'cuda:0')
    watcher.set()
    meta.update({'torch': torch.__version__, 'torch_hip': torch.version.hip, 'load_seconds': round(time.perf_counter() - started, 1),
                 'mem_available_gib_after_load': round(meminfo_gib(), 1), 'head_files': backend.head_files})
    a.output.with_suffix('.meta.json').write_text(json.dumps(meta, indent=2) + '\n')
    n = run_requests(backend, requests, a.output, trace_ids, a.trace_dir, a.resume, a.part_name)
    print(json.dumps({**meta, 'answered': n, 'output': str(a.output), 'sha256': sha(a.output), 'gpu_used': True,
                      'development_reference_only': True}))


if __name__ == '__main__':
    main()
