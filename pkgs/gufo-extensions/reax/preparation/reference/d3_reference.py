#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Batch D3 development oracle: the shipped D3 author runtime, model loaded once.

Delegates loading, prompts, masks, forward and answers to the released
part-d3u/d3_runtime.py (Transformers 5.17.0 source overlay, D3_FAST=0,
D3_FUSED=0, D3_STATE_ONCE=0|1). It implements no model math. Per request it
records per-question probabilities, token counts and the 255 raw readout
logits (recomputed with the runtime's own readout expression from the final
hidden state it returns; the probabilities are re-derived from them as a
self-check). For --trace-requests ids it also writes the residual stream after
each of the 64 decoder layers at every question's last token, plus the
final-norm hidden state, as .npy files.

Modes
  --encode-only   CPU, tokenizer and decision_config only, no weights, no torch
                  device use: renders the prompts with the runtime's own
                  prepare() and records token ids / state-block counts. Checks
                  them against protocol goldens and official token counts.
  --run-gpu       Loads the model once on cuda:0 and answers every request.
                  Only for a GPU job that already holds the lock (see the
                  qualification kit); it never takes or checks the lock.

Request files (--requests, repeatable): JSONL/JSONL.GZ rows with state and
questions (optionally nested under "payload"; id from id or run_id), a REAX
protocol-goldens JSON (cases[], ids prefixed with the file stem) or a single
{state, questions} JSON. The published run's results.jsonl.gz is accepted
as-is; its raw_output.parts.d3u.tokens becomes the official token count.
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

PART = 'd3u'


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


def load_requests(paths):
    """-> list of dict(id, state, questions, golden, official_tokens)."""
    out, seen = [], set()

    def add(rid, state, questions, golden=None, official=None, flagged=False):
        if rid in seen:
            raise ValueError(f'duplicate request id {rid!r}')
        seen.add(rid)
        out.append({'id': rid, 'state': state, 'questions': questions, 'golden': golden, 'official_tokens': official, 'trace': flagged})
    for path in paths:
        path = Path(path)
        stem = path.name.split('.')[0]
        if path.suffixes[-2:] in (['.jsonl', '.gz'],) or path.suffix == '.jsonl':
            with opener(path) as f:
                for number, line in enumerate(f):
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    body = row.get('payload') or row.get('request') or row
                    rid = str(row.get('id') or row.get('run_id') or f'{stem}:{number}')
                    official = None
                    parts = (row.get('raw_output') or {}).get('parts') or row.get('parts') or {}
                    if isinstance(parts.get(PART), dict):
                        official = parts[PART].get('tokens')
                    add(rid, body['state'], body['questions'], None, official, bool(row.get('trace')))
        else:
            data = json.loads(path.read_text(encoding='utf-8'))
            if 'cases' in data:
                for case in data['cases']:
                    req = case['request']
                    add(f"{stem}:{case['id']}", req['state'], req['questions'],
                        {'rows': case.get('d3_rows'), 'info': case.get('d3_info')})
            else:
                add(stem, data['state'], data['questions'])
    return out


def load_encode_only(release, torch_free_device='cpu'):
    """A tokenizer-only D3: the attribute set D3.__init__ builds before it touches weights (same checks, same code
    expressions), so that D3.prepare/text/state_block/run bookkeeping are the shipped ones. No backbone, no readout."""
    import d3_runtime as d3
    from transformers import AutoTokenizer
    root = Path(release) / 'part-d3u'
    config = json.loads((root / 'decision_config.json').read_text(encoding='utf-8'))
    model = d3.D3.__new__(d3.D3)
    model.root, model.config, model.manifest = root, config, None
    model.prompt = config.get('prompt', 'd3')
    model.prompt_layout = config.get('prompt_layout')
    model.attention_mode = config.get('attention_mode', 'causal')
    model.blocked = model.attention_mode == 'prefix_bidir'
    model.temperature = float(config.get('temperature', 1.0))
    model.temperature_by_questions = d3.temperature_table(config.get('temperature_by_questions'), 'decision_config.json')
    limit = config.get('max_length')
    model.context_limit = int(limit) if limit else None
    validated = config.get('validated_length')
    model.validated_length = int(validated) if validated else None
    model.max_length = model.question_cap(False)
    model.permutation_average = False
    model.batch_size = d3.DEFAULT_BATCH_SIZE
    model.model_name = root.name
    model.tokenizer = AutoTokenizer.from_pretrained(str(root))
    model.tokenizer.padding_side = 'left'
    codes, token_ids = d3.answer_codes(model.tokenizer)
    if config.get('codes') != codes or config.get('token_ids') != token_ids:
        raise ValueError('decision_config codes/token_ids differ from the tokenizer')
    model.codes, model.token_ids = codes, token_ids
    model.image_unavailable = model.video_unavailable = 'encode-only'
    return model


def question_blocks(model, prepared):
    """State-once accounting as D3._run_state_once does it: usage = state block + each question block."""
    keys = prepared.runnable
    sizes = {prepared.states[k] for k in keys}
    if len(sizes) != 1:
        raise RuntimeError(f'questions of a request have different state blocks: {sorted(sizes)}')
    state = sizes.pop()
    return state, {k: len(prepared.sequences[k]) - state for k in keys}


def encode_record(model, request):
    prepared = model.prepare(request['state'], request['questions'])
    rec = {'id': request['id'], 'errors': prepared.errors, 'questions': {}}
    state = None
    if prepared.runnable:
        state, pieces = question_blocks(model, prepared)
    for key in prepared.runnable:
        rec['questions'][key] = {'prompt_tokens': len(prepared.sequences[key]), 'state_block_tokens': prepared.states[key],
                                 'question_block_tokens': pieces[key], 'options': len(prepared.questions[key].keys),
                                 'ids_sha256': hashlib.sha256(json.dumps(prepared.sequences[key]).encode()).hexdigest()}
    keys = prepared.runnable
    rec['tokens_state_once'] = (state + sum(pieces.values())) if keys else 0   # D3 usage with D3_STATE_ONCE=1 (state counted once)
    rec['tokens_per_row'] = sum(len(prepared.sequences[k]) for k in keys)       # D3 usage with D3_STATE_ONCE=0
    rec['temperature'] = model.temperature_for(len(prepared.questions))
    return rec, prepared


def check_golden(request, prepared, rec):
    """Compare the runtime's token ids and state-block counts with the REAX contract goldens."""
    golden = request['golden']
    if not golden or not golden.get('rows'):
        return None
    problems = []
    rows = {r['key']: r for r in golden['rows']}
    if set(rows) != set(prepared.runnable):
        problems.append(f'keys {sorted(rows)} != {sorted(prepared.runnable)}')
    for key in prepared.runnable:
        row = rows.get(key)
        if row is None:
            continue
        if prepared.sequences[key] != row['ids']:
            problems.append(f'{key}: token ids differ (golden {len(row["ids"])}, runtime {len(prepared.sequences[key])})')
        if prepared.states[key] != row['state_block']:
            problems.append(f'{key}: state block {prepared.states[key]} != golden {row["state_block"]}')
        if len(prepared.questions[key].keys) != row['option_count']:
            problems.append(f'{key}: option count differs')
    if golden.get('info') and abs(golden['info'].get('temperature', rec['temperature']) - rec['temperature']) > 0:
        problems.append(f'temperature {rec["temperature"]} != golden {golden["info"]["temperature"]}')
    return problems


class Tracer:
    """Records, per question, the residual after each decoder layer at the question's last token, the final-norm
    hidden state and the raw 255 readout logits. Works for both D3_STATE_ONCE modes."""

    def __init__(self, model, d3):
        import numpy as np
        import torch
        self.np, self.torch, self.model, self.d3 = np, torch, model, d3
        self.depth = len(model.state_once.stack) if model.state_once is not None else len(model.encoder.stack)
        self.active = False
        self.calls = []           # per forward call: dict(layers=[rows,depth,D], final=[rows,D], batch=[question idx])
        self._finals = []
        self._cur = []
        self._batches = []
        language = model.backbone.language_model
        language.norm.register_forward_hook(self._norm_hook)
        if model.state_once is not None:
            so = model.state_once
            original_layer, original_questions = so._layer, so.questions

            def layer(lyr, softmax, hidden, rope, entry, present):
                out, new = original_layer(lyr, softmax, hidden, rope, entry, present)
                if self.active and entry is not None:
                    n = torch.as_tensor([k - 1 for k in self._lengths], device=out.device)
                    self._cur.append(out[torch.arange(len(self._lengths), device=out.device), n].float().cpu())
                return out, new

            def questions(cache, embeds, lengths, rope):
                self._lengths, self._cur = list(lengths), []
                result = original_questions(cache, embeds, lengths, rope)
                if self.active:
                    self.calls.append(torch.stack(self._cur, 1))
                return result
            so._layer, so.questions = layer, questions
            self._wrap_batches()
        else:
            for lyr in language.layers[:self.depth]:
                lyr.register_forward_hook(self._layer_hook)
            original_logits = model.logits

            def logits(sequences, counts, states=None):
                self._cur = []
                result = original_logits(sequences, counts, states)
                if self.active:
                    self.calls.append(torch.stack(self._cur, 1))
                return result
            model.logits = logits

    def _wrap_batches(self):
        original = self.d3.state_once_batches

        def batches(lengths, state):
            result = original(lengths, state)
            if self.active:
                self._batches = [list(b) for b in result]
            return result
        self.d3.state_once_batches = batches

    def _layer_hook(self, module, args, output):
        if self.active:
            hidden = output[0] if isinstance(output, tuple) else output
            self._cur.append(hidden[:, -1].float().cpu())

    def _norm_hook(self, module, args, output):
        if self.active:
            self._finals.append((output[:, -1] if output.dim() == 3 else output).float().cpu())

    def start(self):
        self.active, self.calls, self._finals, self._batches = True, [], [], []

    def finish(self, n_questions):
        """-> (layers [Q,depth,D], final [Q,D], logits [Q,255]) in question order, float32 numpy."""
        torch = self.torch
        self.active = False
        order = self._batches or [list(range(sum(len(c) for c in self.calls)))]
        if self.model.state_once is None:      # per-row: calls are consecutive chunks of the runnable questions
            order, at = [], 0
            for call in self.calls:
                order.append(list(range(at, at + len(call))))
                at += len(call)
        layers = torch.zeros(n_questions, self.depth, self.calls[0].shape[-1])
        final = torch.zeros(n_questions, self.calls[0].shape[-1])
        if len(order) != len(self.calls) or len(self._finals) != len(self.calls):
            raise RuntimeError(f'trace bookkeeping: {len(order)} batches, {len(self.calls)} layer calls, {len(self._finals)} norms')
        for batch, call, fin in zip(order, self.calls, self._finals):
            for row, q in enumerate(batch):
                layers[q], final[q] = call[row], fin[row]
        readout = self.model.readout.cpu()
        if self.model.readout_dtype == 'float32':
            logits = final.float() @ readout.T
        else:
            logits = torch.nn.functional.linear(final.to(readout.dtype), readout).float()
        return layers.numpy(), final.numpy(), logits.numpy()


def run_requests(model, d3, requests, out_path, trace_ids, trace_dir, resume):
    import numpy as np
    done = set()
    if resume and out_path.exists():
        for line in out_path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                done.add(json.loads(line)['id'])
    tracer = Tracer(model, d3) if trace_ids else None
    with out_path.open('a', encoding='utf-8') as out:
        for request in requests:
            if request['id'] in done:
                continue
            started = time.perf_counter()
            rec, prepared = encode_record(model, request)
            tracing = tracer is not None and request['id'] in trace_ids and prepared.runnable
            if tracing:
                tracer.start()
            probabilities, tokens = model.run(prepared)
            if model.device.type == 'cuda':
                model.torch.cuda.synchronize()
            wall = time.perf_counter() - started
            response = model.respond(prepared, probabilities, tokens)
            rec.update({'usage_input_tokens': tokens, 'probabilities': probabilities, 'response': response,
                        'official_tokens': request['official_tokens'], 'wall_s': round(wall, 4)})
            if request['official_tokens'] is not None:
                rec['tokens_match_official'] = rec['tokens_per_row'] == request['official_tokens']   # official d3u tokens = sum of full prompts
            if tracing:
                layers, final, logits = tracer.finish(len(prepared.runnable))
                safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', request['id'])[:120] + '-' + hashlib.sha256(request['id'].encode()).hexdigest()[:8]
                folder = Path(trace_dir) / safe
                folder.mkdir(parents=True, exist_ok=True)
                files, worst = {}, 0.0
                temperature = model.temperature_for(len(prepared.questions))
                for q, key in enumerate(prepared.runnable):
                    count = len(prepared.questions[key].keys)
                    masked = logits[q].copy()
                    masked[count:] = -np.inf
                    z = np.exp((masked - masked[:count].max()) / temperature)
                    rederived = (z / z.sum())[:count]
                    worst = max(worst, float(np.abs(rederived - np.asarray(probabilities[key])).max()))
                    stem = f'{q:03d}'
                    np.save(folder / f'{stem}.layers.npy', layers[q])
                    np.save(folder / f'{stem}.final.npy', final[q])
                    np.save(folder / f'{stem}.logits255.npy', logits[q])
                    files[key] = {'layers': f'{safe}/{stem}.layers.npy', 'final': f'{safe}/{stem}.final.npy',
                                  'logits255': f'{safe}/{stem}.logits255.npy', 'layers_shape': list(layers[q].shape)}
                rec['trace'] = {'files': files, 'max_abs_prob_rederivation_error': worst}
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            out.flush()
    return len(requests) - len(done)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--run-gpu', action='store_true', help='load the model on cuda:0 and answer the requests')
    p.add_argument('--encode-only', action='store_true', help='CPU: render and tokenize only, no weights')
    p.add_argument('--release', type=Path, required=True)
    p.add_argument('--transformers-source', type=Path, required=True)
    p.add_argument('--source-manifest', type=Path, default=Path(__file__).with_name('reference-sources.json'))
    p.add_argument('--state-once', choices=('0', '1'), required=True)
    p.add_argument('--requests', type=Path, action='append', default=[], help='request file, repeatable')
    p.add_argument('--request', type=Path, help='single {state, questions} JSON (legacy form)')
    p.add_argument('--trace-requests', default='', help='comma-separated request ids (or @file with one id per line)')
    p.add_argument('--trace-flagged', action='store_true', help='also trace every request row with "trace": true')
    p.add_argument('--official', type=Path, help='official-reference JSONL (id, parts.<part>.tokens) for token-count checks')
    p.add_argument('--trace-dir', type=Path)
    p.add_argument('--limit', type=int, help='only the first N requests (smoke tests)')
    p.add_argument('--resume', action='store_true', help='skip request ids already present in --output')
    p.add_argument('--output', type=Path, required=True, help='JSONL (one record per request, flushed each) ')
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
    requests = load_requests(paths)
    if a.official:
        official = load_official(a.official, PART)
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
    os.environ.update(D3_FAST='0', D3_FUSED='0', D3_STATE_ONCE=a.state_once)
    if a.run_gpu:
        if socket.gethostname() != 'strix-coordinator':
            p.error('must run on strix-coordinator')
        if not Path('/dev/kfd').exists():
            p.error('use runtime-test --allow-gpu with the selected render node')
        # compute_python supplies a GPU-hidden closure; only this explicit GPU run removes the overrides, before torch.
        for key in ('HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES', 'CUDA_VISIBLE_DEVICES'):
            os.environ.pop(key, None)
    elif any(os.environ.get(k) != '' for k in ('HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES', 'CUDA_VISIBLE_DEVICES')):
        p.error('--encode-only requires the GPU-hiding variables to be set empty (use compute_python.py)')
    sys.path.insert(0, str(a.transformers_source.resolve()))
    sys.path.insert(0, str(a.release / 'part-d3u'))
    import transformers
    import d3_runtime as d3
    if transformers.__version__ != '5.17.0':
        raise RuntimeError('wrong Transformers version')
    meta = {'schema': 'reax-upstream-d3-reference-v2', 'reax_engine_revision': pins['reax_engine_revision'],
            'release_revision': pins['release_revision'], 'source_manifest_sha256': sha(a.source_manifest),
            'script_sha256': sha(__file__), 'pinned_files_verified': pinned, 'state_once': a.state_once,
            'D3_FAST': '0', 'D3_FUSED': '0', 'transformers': transformers.__version__, 'requests': len(requests),
            'host': socket.gethostname(), 'mode': 'encode-only' if a.encode_only else 'gpu'}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    if a.encode_only:
        model = load_encode_only(a.release)
        bad, matched, mismatched = [], [], []
        with a.output.open('w', encoding='utf-8') as out:
            for request in requests:
                rec, prepared = encode_record(model, request)
                problems = check_golden(request, prepared, rec)
                if problems is not None:
                    rec['golden_problems'] = problems
                    if problems:
                        bad.append((request['id'], problems))
                if request['official_tokens'] is not None:
                    rec['official_tokens'] = request['official_tokens']
                    rec['tokens_match_official'] = rec['tokens_per_row'] == request['official_tokens']   # official d3u tokens = sum of full prompts
                    (matched if rec['tokens_match_official'] else mismatched).append(request['id'])
                out.write(json.dumps(rec, ensure_ascii=False) + '\n')
        summary = {**meta, 'golden_checked': sum(1 for r in requests if r['golden']), 'golden_problems': bad,
                   'official_matched': len(matched),
                   'official_mismatched': mismatched[:20], 'official_mismatch_count': len(mismatched),
                   'gpu_used': False, 'weights_loaded': False, 'output': str(a.output)}
        print(json.dumps(summary))
        sys.exit(1 if bad else 0)
    import torch
    if not getattr(torch.version, 'hip', None):
        raise RuntimeError('expected ROCm Torch')
    kernels = d3.kernel_report()
    for name in ('torch_chunk_gated_delta_rule', 'causal_conv1d_fn'):
        if kernels.get(name) != 'torch-reference':
            raise RuntimeError(f'not the generic Torch reference: {kernels}')
    torch.set_num_threads(4)
    watcher = watch_memory(a.min_avail_gib)
    model = d3.D3.from_pretrained(str(a.release / 'part-d3u'), device='cuda:0', local_files_only=True,
                                  verify='fast', permutation_average=False)
    watcher.set()
    if model.fast is not None or (a.state_once == '1') != (type(model.state_once) is d3.StateOnce):  # state_once_fused is the reason string 'D3_FUSED=0' when fusion is off, so it is not tested; FusedStateOnce fails the type check
        raise RuntimeError('model is not in the requested reference configuration (D3_FAST/D3_FUSED/D3_STATE_ONCE)')
    meta.update({'torch': torch.__version__, 'torch_hip': torch.version.hip, 'kernel_bindings': kernels,
                 'load_seconds': round(model.loaded_seconds, 1), 'mem_available_gib_after_load': round(meminfo_gib(), 1)})
    a.output.with_suffix('.meta.json').write_text(json.dumps(meta, indent=2) + '\n')
    n = run_requests(model, d3, requests, a.output, trace_ids, a.trace_dir, a.resume)
    print(json.dumps({**meta, 'answered': n, 'output': str(a.output), 'sha256': sha(a.output),
                      'gpu_used': True, 'development_reference_only': True}))


if __name__ == '__main__':
    main()
