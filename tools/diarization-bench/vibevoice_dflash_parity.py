#!/usr/bin/env python3
"""Finite native DFlash diagnostic; invoke inside the existing GPU lock/runtime-test.

This never acquires or bypasses a GPU lock and never changes production models.
Each phase makes three fresh processes: plain, teacher-row verification, draft.
A new output directory is mandatory. Exact generated IDs (including EOS) and
raw target row equality are required before any speed ratio is reported.
"""
from __future__ import annotations

import argparse
import array
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

BASE = Path('/tmp/gufo-diarization-bench')
CANDIDATE = BASE / 'vibevoice-port/candidates/r12'
BINARY = CANDIDATE / 'source/build-hip/vibevoice_component_trace'
BINARY_SHA = '80349f785c71a94fd6c85c60ff4121f5b1ed2891990636751868a72a0519e69d'
MANIFEST = BASE / 'vibevoice-port/r12-source-manifest.json'
MANIFEST_SHA = 'a551f68d20632c76d2e8a17e0c91c811c76388f715e4056c2a2a4ad62d7ebb43'
MODEL = BASE / 'models/vibevoice-asr-hf-reference'
DRAFT = Path('/mnt/library/weights/vibevoice-asr-dflash2-bf16-reference')
EOS = 151643


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        h = hashlib.file_digest(stream, 'sha256')
    return h.hexdigest()


def ids(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) % 4:
        raise ValueError(f'invalid token file {path}')
    values = array.array('I')
    if values.itemsize != 4:
        raise RuntimeError('uint32 representation unavailable')
    values.frombytes(data)
    if sys.byteorder != 'little':
        values.byteswap()
    return list(values)


def settings(phase: str) -> tuple[Path, Path, int, list[str]]:
    if phase == 'short':
        ref = BASE / 'runs/vibevoice-component-official-r3'
        return ref/'input.f32', ref/'prompt.u32', 128, ['--noise-mode', 'sample', '--noise', str(ref/'noise.f32')]
    if phase == 'boundary':
        ref = BASE / 'runs/vibevoice-component-official-75s-r1'
        return ref/'input.f32', ref/'prompt.u32', 1024, ['--noise-mode', 'mean']
    return BASE/'runs/vibevoice-input-overlap-http-r1/input.f32', CANDIDATE/'inputs/overlap300.prompt.u32', 3856, ['--noise-mode', 'mean']


def plan(phase: str, output: Path) -> list[tuple[str, list[str]]]:
    waveform, prompt, maximum, noise = settings(phase)
    common = [str(BINARY), '--model', str(MODEL), '--input', str(waveform), '--prompt', str(prompt), '--max-new', str(maximum), '--context', '73728', '--attention-mode', 'aotriton', *noise]
    return [(name, [*common, '--out', str(output/name), *extra]) for name, extra in [
        ('plain', []), ('rows', ['--verify-teacher', str(output/'plain/generated.u32')]), ('draft', ['--draft', str(DRAFT)])]]


def main() -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--phase', choices=['short', 'boundary', 'primary'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--plan-only', action='store_true')
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error('output must be absolute')
    jobs = plan(args.phase, args.output)
    if args.plan_only:
        print(json.dumps({'phase': args.phase, 'jobs': [{'name': n, 'argv': a} for n,a in jobs]}, indent=2))
        return 0
    if digest(BINARY) != BINARY_SHA or digest(MANIFEST) != MANIFEST_SHA:
        raise RuntimeError('candidate binary/source identity changed')
    # The outer orchestrator must own the existing flock for this entire phase.
    args.output.mkdir(exist_ok=False)
    waveform, prompt, maximum, _ = settings(args.phase)
    receipt = {'schema_version': 1, 'phase': args.phase, 'binary_sha256': BINARY_SHA, 'source_manifest_sha256': MANIFEST_SHA,
               'helper_sha256': digest(Path(__file__)), 'target_revision': 'f22241c2062b3b25272bf117397e03d73381037a',
               'draft_revision': '795e2a5df698ecf54b99bd629aca50758d062be9', 'draft_model_sha256': digest(DRAFT/'model.safetensors'),
               'waveform_sha256': digest(waveform), 'prompt_sha256': digest(prompt), 'jobs': [], 'qualified': False}
    target = args.output/'receipt.json'
    target.write_text(json.dumps(receipt, indent=2)+'\n')
    for name, argv in jobs:
        started = time.monotonic()
        with (args.output/f'{name}.stdout').open('wb') as stdout, (args.output/f'{name}.stderr').open('wb') as stderr:
            proc = subprocess.run(argv, stdout=stdout, stderr=stderr, timeout=1200, check=False)
        entry = {'name': name, 'argv': argv, 'exit_code': proc.returncode, 'process_wall_seconds': time.monotonic()-started}
        receipt['jobs'].append(entry)
        target.write_text(json.dumps(receipt, indent=2)+'\n')
        if proc.returncode:
            raise RuntimeError(f'{name} failed, see immutable diagnostics in {args.output}')
        if name == 'rows':
            rows = json.loads((args.output/'rows/target-row-parity.json').read_text())
            if [r['rows'] for r in rows] != [1,2,4,8] or not all(r['bitwise_equal'] is True for r in rows):
                raise RuntimeError('target row parity receipt failed')
        elif name == 'plain':
            tokens = ids(args.output/'plain/generated.u32')
            if not tokens or len(tokens) > maximum or tokens[-1] != EOS or EOS in tokens[:-1]:
                raise RuntimeError('plain baseline did not end exactly at target EOS')
    plain = ids(args.output/'plain/generated.u32')
    draft = ids(args.output/'draft/generated.u32')
    equal = plain == draft
    receipt.update({'exact_ids_equal': equal, 'plain_tokens': len(plain), 'draft_tokens': len(draft),
                    'first_mismatch': next((i for i,(a,b) in enumerate(zip(plain,draft)) if a!=b), min(len(plain),len(draft)) if not equal else None),
                    'plain_ids_sha256': digest(args.output/'plain/generated.u32'), 'draft_ids_sha256': digest(args.output/'draft/generated.u32')})
    if equal:
        p = json.loads((args.output/'plain/speculative.json').read_text())
        d = json.loads((args.output/'draft/speculative.json').read_text())
        receipt.update({'qualified': True, 'plain': p, 'draft': d,
                        'generation_speed_ratio': p['decode_seconds']/d['decode_seconds']})
    target.write_text(json.dumps(receipt, indent=2)+'\n')
    if not equal:
        raise RuntimeError('DFlash changed target IDs; performance qualification withheld')
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
