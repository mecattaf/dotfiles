#!/usr/bin/env python3
"""Experimental whole-fixture native Streaming-7B capture; no publication path.

Run only under the external GPU lock. Native CLI does all inference. This
stdlib adapter preserves typed chunk bounds, raw text and actual device proof.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import re
import resource
import subprocess
import time

from diarizer_common import arguments, capture

MODEL = 'microsoft/VibeVoice-ASR-Streaming-7B'
REVISION = '60d858b518b4e19d404af3737f848fc185b30177'
SOURCE_REVISION = '1541f590c7099820f10ea012f48d2399282df69f'
RATE, CHUNK = 24000, 22 * 3200
EVENTS = frozenset({'[Silence]', '[Environmental Sounds]', '[Human Sounds]', '[Music]', '[Footsteps]', '[Noise]'})
SPEAKER = re.compile(r'Speaker\s+(\d+)\s*:', re.IGNORECASE)
UNATTRIBUTED = 'unattributed'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def strict_json(text):
    def pairs(values):
        value = {}
        for key, item in values:
            if key in value:
                raise ValueError('duplicate native JSON key: ' + key)
            value[key] = item
        return value
    def constant(value):
        raise ValueError('nonfinite native JSON constant: ' + value)
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def context_with_language(context, language):
    if len(context.encode()) > 16384 or len(language.encode()) > 64 or any(c in language for c in '\r\n\0'):
        raise ValueError('invalid native context/language hint')
    value = context + ('\n' if context else '') + 'Spoken language hint: ' + language if language else context
    if len(value.encode()) > 16384:
        raise ValueError('composed native context exceeds limit')
    return value


def speaker_ranges(text):
    ranges, first, speaker = [], 0, UNATTRIBUTED
    for match in SPEAKER.finditer(text):
        ranges.append((first, match.start(), speaker))
        first, speaker = match.end(), 'speaker:' + match.group(1)
    ranges.append((first, len(text), speaker))
    return ranges


def chunk_rows(chunks):
    """The native presentation parser: whole-text tags, original chunk bounds."""
    text = ''.join(chunk['text'] for chunk in chunks)
    ranges, rows, offset = speaker_ranges(text), [], 0
    for chunk in chunks:
        end = offset + len(chunk['text'])
        for first, last, speaker in ranges:
            a, b = max(first, offset), min(last, end)
            if a < b and text[a:b].strip():
                rows.append(dict(start=chunk['start'], end=chunk['end'],
                                 speaker=None if speaker == UNATTRIBUTED else speaker,
                                 text=text[a:b].strip()))
        offset = end
    return text, rows


def scoring_views(text, typed_rows, duration):
    """Keep activity geometry; cpWER uses literal text across chunk splits."""
    if not isinstance(text, str) or not isinstance(typed_rows, list):
        raise ValueError('native text/segments have invalid types')
    ranges = speaker_ranges(text)
    covered = [c.isspace() for c in text]
    for match in SPEAKER.finditer(text):
        covered[match.start():match.end()] = [True] * (match.end() - match.start())
    mapped, cursor, segments, events = [], 0, [], []
    for index, row in enumerate(typed_rows):
        if not isinstance(row, dict):
            raise ValueError('native typed row must be an object')
        a, b, content, speaker = row.get('start'), row.get('end'), row.get('text'), row.get('speaker')
        if (any(isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) for t in (a, b))
                or not 0 <= a < b <= duration + 1e-6 or not isinstance(content, str) or not content):
            raise ValueError('invalid native typed chunk row')
        if speaker is not None and (not isinstance(speaker, str) or not speaker.strip()):
            raise ValueError('invalid native typed speaker')
        speaker = speaker if speaker is not None else UNATTRIBUTED
        at = text.find(content, cursor)
        selected = None
        while at >= 0:
            selected = next(((first, end, label) for first, end, label in ranges
                             if first <= at and at + len(content) <= end and label == speaker), None)
            if selected is not None:
                break
            at = text.find(content, at + 1)
        if selected is None:
            raise ValueError('typed text/speaker cannot be matched to literal native text')
        end = at + len(content)
        covered[at:end] = [True] * len(content)
        cursor = end
        event = content.strip() in EVENTS
        mapped.append(dict(first=at, last=end, row=index, speaker=speaker, event=event))
        if event:
            events.append(dict(source_segment_index=index, **copy.deepcopy(row)))
        else:
            segments.append({**copy.deepcopy(row), 'speaker': speaker})
    if not all(covered):
        raise ValueError('typed rows omit or alter literal native text')
    lexical, spans = [], []
    for first, end, speaker in ranges:
        excluded = [m for m in mapped if m['event'] and first <= m['first'] < end]
        pieces, begin = [], first
        for event in excluded:
            pieces.append((begin, event['first']))
            begin = event['last']
        pieces.append((begin, end))
        for a, b in pieces:
            if not text[a:b].strip():
                continue
            contributing = [m for m in mapped if not m['event'] and m['first'] < b and m['last'] > a]
            if not contributing:
                raise ValueError('literal lexical range has no contributing chunk')
            rows = [typed_rows[m['row']] for m in contributing]
            lexical.append(dict(start=min(row['start'] for row in rows),
                                end=max(row['end'] for row in rows),
                                speaker=speaker, text=text[a:b]))
            spans.append(dict(first=a, last=b, source_segment_indices=[m['row'] for m in contributing]))
    return dict(segments=segments, non_speech_events=events,
                transcription_segments=lexical, transcription_timing_kind='chunk_bounds',
                transcription_char_spans=spans, native_typed_segments=copy.deepcopy(typed_rows))


def normalize_native(raw, duration):
    if raw.get('backend') != 'vibevoice-streaming-native-hip':
        raise ValueError('unexpected native provider/backend')
    native_duration = raw['audio_samples'] / raw['sample_rate']
    if raw['sample_rate'] != RATE or abs(native_duration - duration) > 1 / RATE:
        raise ValueError('native duration/rate differs from source')
    proof = raw.get('inference_provenance', {})
    if not isinstance(proof.get('source'), str) or 'vibevoice-streaming-native-hip:60d858:' not in proof['source']:
        raise ValueError('missing native streaming source proof')
    for name in ('audio_encoder', 'text_decoder'):
        component = proof.get(name, {})
        if not (component.get('backend') == 'hip' and component.get('device_type') == 'gpu'
                and component.get('execution_verified') is True and component.get('cpu_fallback') is False
                and isinstance(component.get('device_name'), str) and component['device_name'].strip()):
            raise ValueError('missing verified GPU execution: ' + name)
    if raw.get('words'):
        raise ValueError('streaming checkpoint does not provide native word times')
    if not isinstance(raw.get('raw_model_text'), str):
        raise ValueError('native raw model text is unavailable')
    rows = raw.get('segments', [])
    if rows and raw.get('segment_timestamp_source') != 'chunk_bounds':
        raise ValueError('native streaming must explicitly label chunk bounds')
    chunks = raw.get('chunks')
    expected = math.ceil(duration * RATE / CHUNK - 1e-9)
    if isinstance(chunks, bool) or not isinstance(chunks, int) or not 0 <= chunks <= expected:
        raise ValueError('invalid native processed chunk count')
    if not raw.get('incomplete') and chunks != expected:
        raise ValueError('native complete flag does not cover every input chunk')
    covered = min(duration, chunks * CHUNK / RATE)
    if any(row.get('end', math.inf) > covered + 1e-6 for row in rows):
        raise ValueError('native rows exceed processed chunks')
    views = scoring_views(raw['text'], rows, duration)
    return dict(**views, status='partial' if raw.get('incomplete') else 'complete',
                covered_until=covered, raw_text=raw['raw_model_text'],
                visible_text=raw['text'], words=[], expected_chunks=expected, processed_chunks=chunks)


def run(args, result, emit):
    result['produces_text'] = True
    if args.mode != 'recording' or args.paced:
        raise ValueError('this pilot is unpaced finished-input Transcribe; live timing is separate')
    if not 0 < result['audio_duration'] <= 480:
        raise ValueError('single-session pilot is bounded to eight minutes')
    if args.model_revision and args.model_revision != REVISION:
        raise ValueError('wrong streaming checkpoint revision')
    context_with_language(args.context, args.language)
    config = json.loads((args.model_dir / 'preprocessor_config.json').read_text())
    expected = dict(target_sample_rate=RATE, speech_tok_compress_ratio=3200,
                    chunk_frames=22, lookahead_frames=4, normalize_audio=False)
    if {key: config.get(key) for key in expected} != expected:
        raise ValueError('wrong streaming checkpoint geometry/normalization')
    runtime = result['runtime']
    runtime.update(audio_sha256=sha(args.audio), binary=str(args.gufo.resolve()),
                   binary_sha256=sha(args.gufo), context_capacity=args.context_capacity,
                   literal_context=args.context, language=args.language,
                   effective_prompt_context=context_with_language(args.context, args.language),
                   max_total_tokens=args.max_total_tokens, seed=args.noise_seed,
                   session_resets=[], continuous_noise=True, source_revision=SOURCE_REVISION,
                   checkpoint_config_sha256=sha(args.model_dir / 'config.json'),
                   processor_sha256=sha(args.model_dir / 'preprocessor_config.json'),
                   tokenizer_sha256=sha(args.model_dir / 'tokenizer.json'),
                   measurement_scope='one cold native CLI process including model load; unpaced whole input',
                   publication_qualified=False)
    elf = args.gufo.parent / '.gufo-wrapped'
    if elf.is_file():
        runtime['elf_sha256'] = sha(elf)
    argv = [str(args.gufo), 'transcribe', '--model', str(args.model_dir),
            '--context', str(args.context_capacity), '--max-tokens', str(args.max_total_tokens),
            '--vibevoice-noise-seed', str(args.noise_seed), '--format', 'json']
    if args.context:
        argv += ['--prompt', args.context]
    if args.language:
        argv += ['--language', args.language]
    argv.append(str(args.audio))
    runtime['native_argv'] = argv
    native = args.output.with_suffix('.native.json')
    stderr = args.output.with_suffix('.stderr.log')
    started = time.monotonic()
    with native.open('xb') as out, stderr.open('xb') as err:
        completed = subprocess.run(argv, stdout=out, stderr=err, check=False)
    runtime.update(native_wall_seconds=time.monotonic() - started, native_exit_code=completed.returncode,
                   native_output_path=str(native), native_output_sha256=sha(native), stderr_sha256=sha(stderr),
                   native_peak_host_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    if sha(args.audio) != runtime['audio_sha256']:
        raise ValueError('source audio changed during native invocation')
    if completed.returncode:
        raise RuntimeError('native CLI failed; immutable stdout/stderr retained')
    raw = strict_json(native.read_text())
    emit(dict(event='native_result', native=raw))
    result.update(normalize_native(raw, result['audio_duration']))
    runtime.update(inference_provenance=raw['inference_provenance'], native_timings=raw.get('timings'),
                   native_generated_tokens=raw.get('generated_tokens'), native_chunks=raw.get('chunks'),
                   native_alignment_status=raw.get('alignment_status'), source_audio_unchanged=True)
    result['limitations'] = ['Experimental single-session chunk-bound diarization, not native speech/word timing.',
        'Whole-fixture global speaker permutation; unknown speaker text remains unattributed.',
        'Exact six nonlexical event rows are retained outside speech metrics.',
        'cpWER concatenates literal model text across chunk splits; no inserted whitespace or spelling repair.']


if __name__ == '__main__':
    parser = arguments(__doc__)
    parser.add_argument('--gufo', type=Path, required=True)
    parser.add_argument('--context-capacity', type=int, default=65536)
    parser.add_argument('--max-total-tokens', type=int, default=65536)
    parser.add_argument('--noise-seed', type=int, default=42)
    parser.add_argument('--context', default='')
    parser.add_argument('--language', default='en')
    args = parser.parse_args()
    if not 1 <= args.max_total_tokens <= 65536 or not 2 <= args.context_capacity <= 131072 or not 0 <= args.noise_seed < 2**64:
        parser.error('invalid bounded tokens/context/noise seed')
    raise SystemExit(capture(args, 'gufo:' + MODEL, 'chunk_bounds', run))
