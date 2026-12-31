"""Opt-in, complete-recording Gufo ASR with immutable HTTP evidence.

Anonymous model speakers are independent of the legacy near/far identities.
No lexical cleanup, duplicate reduction or inferred alignment runs here.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import secrets
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from . import __version__
from .pipeline import format_time, load_json, wav_seconds, write_json_exclusive, write_text_final


MAX_RESPONSE_BYTES = 64 * 1024 * 1024
TIMESTAMP_SOURCES = {"native", "forced_alignment", "chunk_bounds"}
# Finite, versioned rich-output policy. These exact nonlexical descriptions
# remain in the transcript, with their original optional speaker IDs. Other
# bracketed text is not assumed to be a sound event.
NON_SPEECH_EVENTS = frozenset({"[Silence]", "[Environmental Sounds]", "[Human Sounds]",
                              "[Music]", "[Footsteps]", "[Noise]"})
RICH_EVENT_POLICY = "explicit-nonlexical-v2-native-event-points"


def output_token_budget(duration: float, requested: int | None,
                        model: str = "nemotron-3.5-transcribe") -> int:
    if requested is not None:
        if not 1 <= requested <= 65536:
            raise ValueError("ASR output budget must be between 1 and 65536")
        return requested
    # VibeVoice's native JSON carries timestamps and a speaker field for each
    # utterance. The retained 1,049-second BF16 reference needed 7,980 tokens,
    # exceeding the 6,321-token Nemotron text budget. Preserve enough room for
    # those records; the server still enforces the actual configured context.
    if model == "vibevoice-asr":
        return min(65536, math.ceil(12 * duration) + 256)
    return min(65536, math.ceil(6 * duration) + 24)


def transcriptions_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.fragment or parts.query:
        raise ValueError("ASR endpoint must be an HTTP(S) URL without credentials, query or fragment")
    path = parts.path.rstrip("/")
    if path.endswith("/v1/audio/transcriptions"):
        pass
    elif path.endswith("/v1"):
        path += "/audio/transcriptions"
    else:
        path += "/v1/audio/transcriptions"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def source_identity(path: Path) -> dict[str, Any]:
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise RuntimeError("mixed recording changed while its identity was read")
    # Compute scratch has a fresh directory name on every dispatch. Its path
    # is not an input change: the logical capture name, bytes and metadata are.
    return {"path": path.name, "size": after.st_size, "mtime_ns": after.st_mtime_ns,
            "sha256": digest.hexdigest()}


def request_transcription(url: str, audio: Path, fields: dict[str, str], timeout: int) -> dict[str, Any]:
    """One streaming multipart upload, no retry and no local model probe."""
    boundary = "call-diarize-" + secrets.token_hex(16)
    prefix = b""
    for key, value in fields.items():
        prefix += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n").encode()
    prefix += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"mix.wav\"\r\n"
               "Content-Type: audio/wav\r\n\r\n").encode()
    suffix = f"\r\n--{boundary}--\r\n".encode()
    parts = urlsplit(url)
    connection_type = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(parts.hostname, parts.port, timeout=timeout)
    started = time.monotonic()
    uploaded = hashlib.sha256()
    try:
        connection.putrequest("POST", parts.path)
        connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        connection.putheader("Content-Length", str(len(prefix) + audio.stat().st_size + len(suffix)))
        connection.putheader("X-Real-IP", "call-diarize")
        connection.endheaders()
        connection.send(prefix)
        with audio.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                connection.send(block)
                uploaded.update(block)
        connection.send(suffix)
        response = connection.getresponse()
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise RuntimeError("Gufo ASR response exceeds the 64 MiB limit")
        return {"status": response.status, "body": body,
                "content_type": response.getheader("Content-Type", ""),
                "wall_seconds": time.monotonic() - started,
                "uploaded_sha256": uploaded.hexdigest()}
    finally:
        # Interruptions close the transport. Gufo and its provider own model
        # cancellation; this client never starts another request as a fallback.
        connection.close()


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be finite numeric seconds")
    return float(value)


def _clamped_to_edge(entry: dict[str, Any], reported_duration: float) -> bool:
    """A segment Gufo clamped to nothing at either end of the recording.

    Gufo moves a bound up to one second outside the audio to the nearest edge,
    so a segment lying wholly outside keeps its text and speaker but no length.
    """
    return entry["start"] == entry["end"] and entry["end"] in (0, reported_duration)


def validate_response(value: Any, duration: float) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("text"), str):
        raise ValueError("Gufo ASR response must contain the complete text string")
    if "raw_model_text" in value and not isinstance(value["raw_model_text"], str):
        raise ValueError("Gufo raw_model_text must be a string when supplied")
    reported_duration = _number(value.get("duration"), "duration")
    if abs(reported_duration - duration) > max(0.02, 1 / 16000):
        raise ValueError("Gufo ASR response duration does not match the whole recording")
    # Gufo clamps bounds to its own duration, counted in resampled frames.
    latest_end = max(duration, reported_duration) + 1e-6
    for name, text_key in (("segments", "text"), ("words", "word")):
        entries = value.get(name, [])
        if not isinstance(entries, list):
            raise ValueError(f"Gufo {name} must be an array")
        provenance_key = "segment_timestamp_source" if name == "segments" else "word_timestamp_source"
        if entries and value.get(provenance_key) not in TIMESTAMP_SOURCES:
            raise ValueError(f"Gufo {name} lack explicit timestamp provenance")
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get(text_key), str):
                raise ValueError(f"Gufo {name} have an invalid text field")
            start, end = _number(entry.get("start"), "start"), _number(entry.get("end"), "end")
            # Native rich events can be instantaneous. Preserve their exact
            # points; speech activity must still occupy a nonempty interval.
            event_point = (name == "segments" and value.get(provenance_key) == "native"
                           and entry[text_key].strip() in NON_SPEECH_EVENTS)
            if (start < 0 or end < start or end > latest_end
                    or (name == "segments" and end == start and not event_point
                        and not _clamped_to_edge(entry, reported_duration))):
                raise ValueError(f"Gufo {name} contain out-of-recording or reversed bounds")
            if "id" in entry and (isinstance(entry["id"], bool) or not isinstance(entry["id"], int)):
                raise ValueError(f"Gufo {name} IDs must be integers")
            if "speaker" in entry and (not isinstance(entry["speaker"], str) or not entry["speaker"].strip()):
                raise ValueError("Gufo speaker IDs must be nonempty anonymous strings")
    unaligned = value.get("unaligned_words", 0)
    if isinstance(unaligned, bool) or not isinstance(unaligned, int) or unaligned < 0:
        raise ValueError("unaligned_words must be a nonnegative integer")
    if "incomplete" in value and not isinstance(value["incomplete"], bool):
        raise ValueError("incomplete must be boolean")
    for key in ("alignment_status", "timestamp_failure_reason"):
        if key in value and not isinstance(value[key], str):
            raise ValueError(f"{key} must be text")
    return value


def gpu_evidence(value: dict[str, Any]) -> tuple[bool, list[str]]:
    """Require execution evidence for both model components, never GPU config."""
    provenance = value.get("inference_provenance")
    reasons = []
    if not isinstance(provenance, dict) or not isinstance(provenance.get("source"), str) or not provenance["source"].strip():
        return False, ["Gufo did not provide verified model execution provenance."]
    for component in ("audio_encoder", "text_decoder"):
        evidence = provenance.get(component)
        if (not isinstance(evidence, dict) or evidence.get("device_type") != "gpu"
                or evidence.get("execution_verified") is not True or evidence.get("cpu_fallback") is not False
                or not isinstance(evidence.get("device_name"), str) or not evidence["device_name"].strip()
                or not isinstance(evidence.get("backend"), str)
                or evidence["backend"].lower() not in {"vulkan", "hip", "rocm", "cuda", "metal"}):
            reasons.append(f"Gufo did not prove GPU execution without CPU fallback for {component}.")
    return not reasons, reasons


def known_speaker(value: Any) -> str | None:
    if not isinstance(value, str) or value.strip().casefold() in {
        "", "unknown", "unavailable", "unassigned", "none", "null", "-1", "?",
        "slot:-1", "slot:unknown", "slot:unavailable",
    }:
        return None
    return value


def readable_word_turns(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group consecutive acoustic labels for display, keeping every word.

    This does not alter activity spans, word times, speaker IDs or their order
    in the JSON evidence. Interleaved speaker runs retain overlapping ranges.
    """
    turns: list[dict[str, Any]] = []
    for word in words:
        speaker = known_speaker(word.get("speaker"))
        if not turns or turns[-1]["speaker"] != speaker:
            turns.append({"start": word["start"], "end": word["end"],
                          "speaker": speaker, "words": [word["word"]]})
        else:
            turn = turns[-1]
            turn["start"] = min(turn["start"], word["start"])
            turn["end"] = max(turn["end"], word["end"])
            turn["words"].append(word["word"])
    return turns


def raw_decoder_text_available(value: dict[str, Any]) -> bool:
    raw = value.get("raw_model_text")
    return isinstance(raw, str) and bool(raw.strip())


def transcript_granularity(value: dict[str, Any]) -> str:
    """Use native evidence, without deriving word times from utterances."""
    if value.get("words"):
        return "word"
    segments = value.get("segments", [])
    if (value.get("segment_timestamp_source") == "native" and segments
            and all(row.get("text", "").strip() for row in segments)):
        return "utterance"
    return "none"


def timed_text_conserved(value: dict[str, Any]) -> bool:
    """Check every lexical token, including repeats, without reordering audio.

    Overlapping speakers can put native aligned words in a different order
    from the decoder's speaker streams. Compare whitespace tokens as a multiset;
    do not change punctuation, case, spelling or repetition to force a match.
    """
    granularity = transcript_granularity(value)
    rows = value.get("words", []) if granularity == "word" else value.get("segments", [])
    key = "word" if granularity == "word" else "text"
    return Counter(value["text"].split()) == Counter(
        token for row in rows for token in row.get(key, "").split())


def review_reasons(value: dict[str, Any]) -> list[str]:
    reasons = []
    if (value["text"].strip() or value.get("words")) and not raw_decoder_text_available(value):
        reasons.append("Native raw decoder text is unavailable; only API transcript text is retained.")
    if value.get("incomplete"):
        reasons.append("The model reported an incomplete transcription.")
    if value.get("unaligned_words", 0):
        reasons.append(f"Word timing is unavailable for {value['unaligned_words']} word(s); all lexical text is retained.")
    if value.get("timestamp_failure_reason"):
        reasons.append("Timestamp alignment: " + value["timestamp_failure_reason"])
    if value.get("alignment_status") not in (None, "aligned", "complete"):
        reasons.append("Alignment status: " + value["alignment_status"])
    if value["text"].strip() and not value.get("segments"):
        reasons.append("Native speaker/timestamp segments are unavailable for the transcript.")
    if any(_clamped_to_edge(item, value["duration"])
           and item["text"].strip() not in NON_SPEECH_EVENTS
           for item in value.get("segments", [])):
        reasons.append("A speech segment was clamped to the edge of the recording; its native time is lost.")
    if any(known_speaker(item.get("speaker")) is None
           and item.get("text", "").strip() not in NON_SPEECH_EVENTS
           for item in value.get("segments", [])):
        reasons.append("Some native segments have no speaker attribution.")
    if value["text"].strip() and transcript_granularity(value) == "none":
        reasons.append("Word-aligned transcription is unavailable; the complete model text is retained.")
    if not timed_text_conserved(value):
        reasons.append("The timed transcript does not conserve every decoded lexical token and repetition.")
    if any(known_speaker(item.get("speaker")) is None for item in value.get("words", [])):
        reasons.append("Some words have missing or unknown acoustic speaker attribution; no identity was inferred.")
    if value.get("words") and value.get("word_timestamp_source") not in {"native", "forced_alignment"}:
        reasons.append("Word timestamps are coarse chunk bounds; native or forced-alignment word timing is required for publication.")
    return reasons


def _write_once(path: Path, value: Any) -> None:
    if path.exists():
        if load_json(path) != value:
            raise RuntimeError(f"existing Gufo evidence has different inputs/options: {path}")
    else:
        write_json_exclusive(path, value)


def _copy_candidate_evidence(original: Path, candidate: Path, cached: dict[str, Any]) -> None:
    """Retain the exact selected request/cache/body without copying other attempts."""
    body_name = cached["http"]["body_file"]
    names = ("run-config.json", "mix.response.json", body_name)
    if len(set(names)) != 3 or Path(body_name).name != body_name:
        raise RuntimeError("invalid Gufo candidate raw evidence names")
    evidence = {name: (original / name).read_bytes() for name in names}
    if (json.loads(evidence["run-config.json"]) != cached["request"]
            or json.loads(evidence["mix.response.json"]) != cached
            or hashlib.sha256(evidence[body_name]).hexdigest() != cached["http"]["body_sha256"]
            or json.loads(evidence[body_name]) != cached["response"]):
        raise RuntimeError("Gufo raw evidence changed before candidate retention")
    for name, payload in evidence.items():
        target = candidate / name
        if target.is_symlink() or (target.exists() and target.read_bytes() != payload):
            raise RuntimeError(f"refusing different existing Gufo candidate evidence: {target}")
    candidate.mkdir(parents=True, exist_ok=True)
    for name, payload in evidence.items():
        target = candidate / name
        if not target.exists():
            with target.open("xb") as destination:
                destination.write(payload)


def structured_payload_sha256(payload: dict[str, Any]) -> str:
    """Bind only transcript data; the embedded manifest contains this digest."""
    fields = {key: payload[key] for key in ("text", "segments", "words", "raw_model_text")}
    encoded = json.dumps(fields,
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def configured_revision(model: str, explicit: str | None,
                        environ: dict[str, str] | None = None) -> str:
    """Resolve one model's configured identity without borrowing another's."""
    if explicit is not None:
        return explicit
    environment = os.environ if environ is None else environ
    raw = environment.get("CALL_DIARIZE_ASR_MODEL_REVISIONS", "{}")
    try:
        revisions = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise ValueError("CALL_DIARIZE_ASR_MODEL_REVISIONS must be a JSON object of model/revision strings") from error
    if (not isinstance(revisions, dict)
            or any(not isinstance(model_id, str) or not model_id.strip()
                   or not isinstance(revision, str) or not revision.strip()
                   for model_id, revision in revisions.items())):
        raise ValueError("CALL_DIARIZE_ASR_MODEL_REVISIONS must contain nonempty model/revision strings")
    if model in revisions:
        return revisions[model]
    # The historical single revision belongs to the existing NVIDIA default.
    # Changing only --asr-model must never lend that identity to another model.
    if model == "nemotron-3.5-transcribe":
        return environment.get("CALL_DIARIZE_ASR_REVISION", "")
    return ""


def execute(args, hotwords: str) -> int:
    revision = configured_revision(args.asr_model, args.asr_revision)
    call_dir = args.call_dir.expanduser().resolve()
    audio = call_dir / "mix.wav"
    duration = wav_seconds(audio)
    if not 0 < duration <= 3600:
        raise ValueError("Gufo post-call ASR requires a finished mixed recording of at most one hour")
    if args.asr_timeout < 1:
        raise ValueError("ASR timeout must be positive")
    max_tokens = output_token_budget(duration, args.asr_max_tokens, args.asr_model)
    output = args.gufo_output_dir.expanduser().resolve() if args.gufo_output_dir else (
        call_dir if args.gufo_publish else call_dir / "gufo-candidate"
    )
    output = output.resolve()
    raw_root = output / ("asr-raw-gufo" if output == call_dir else "asr-raw")
    source = source_identity(audio)
    endpoint = transcriptions_url(args.asr_endpoint)
    identity = {"schema": 1, "backend": "gufo", "pipeline_version": __version__,
                "source": source, "endpoint": endpoint, "model": args.asr_model,
                "configured_revision": revision,
                "prompt_sha256": hashlib.sha256(hotwords.encode()).hexdigest(),
                "language": "en", "max_tokens": max_tokens,
                "max_tokens_requested": args.asr_max_tokens}
    _write_once(raw_root / "run-config.json", identity)
    cache_path = raw_root / "mix.response.json"
    if cache_path.exists():
        if not revision:
            raise RuntimeError("reusing Gufo evidence requires --asr-revision; use a new candidate output directory for an unpinned experiment")
        cached = load_json(cache_path)
        if cached.get("request") != identity:
            raise RuntimeError("cached Gufo ASR request identity does not match current inputs")
        http = cached.get("http", {})
        body_name = http.get("body_file")
        if not isinstance(body_name, str) or Path(body_name).name != body_name:
            raise RuntimeError("cached Gufo ASR response lacks its raw body receipt")
        body = (raw_root / body_name).read_bytes()
        if (hashlib.sha256(body).hexdigest() != http.get("body_sha256")
                or json.loads(body) != cached.get("response")):
            raise RuntimeError("cached Gufo ASR response differs from its immutable raw body")
    else:
        attempt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "-" + secrets.token_hex(4)
        record: dict[str, Any] = {"request": identity, "prompt": hotwords}
        try:
            response = request_transcription(endpoint, audio, {
                "model": args.asr_model, "response_format": "verbose_json", "language": "en",
                "prompt": hotwords, "max_tokens": str(max_tokens), "temperature": "0",
            }, args.asr_timeout)
            body = response.pop("body")
            body_path = raw_root / f"attempt-{attempt}.body"
            with body_path.open("xb") as destination:
                destination.write(body)
            record.update(response, body_file=body_path.name, body_sha256=hashlib.sha256(body).hexdigest())
            if source_identity(audio) != source or response["uploaded_sha256"] != source["sha256"]:
                raise RuntimeError("mixed recording changed during Gufo transcription; response cannot be reused")
            if response["status"] != 200:
                raise RuntimeError(f"Gufo ASR returned HTTP {response['status']}; raw response retained at {body_path}")
            value = json.loads(body)
            validate_response(value, duration)
            cached = {"request": identity, "response": value, "http": record}
            write_json_exclusive(cache_path, cached)
        except BaseException as error:
            record["error"] = {"type": type(error).__name__, "message": str(error)}
            write_json_exclusive(raw_root / f"attempt-{attempt}.json", record)
            raise
    value = validate_response(cached["response"], duration)
    if source_identity(audio) != source:
        raise RuntimeError("mixed recording changed before publication")
    gpu_backed, gpu_reasons = gpu_evidence(value)
    reasons = review_reasons(value) + gpu_reasons
    if not revision:
        reasons.append("No configured checkpoint/Gufo/extension revision identity was supplied.")
    observed_revision = value.get("inference_provenance", {}).get("revision") if isinstance(value.get("inference_provenance"), dict) else None
    if observed_revision is not None and observed_revision != revision:
        reasons.append("The service-observed revision differs from the configured revision identity.")
    qualified = gpu_backed and not reasons
    payload = {"text": value["text"], "segments": value.get("segments", []),
               "words": value.get("words", []), "raw_model_text": value.get("raw_model_text")}
    point_words = sum(word["start"] == word["end"] for word in payload["words"])
    raw_available = raw_decoder_text_available(value)
    lexical_empty = not value["text"].strip() and not payload["words"]
    manifest = {"schema": 2, "pipeline_version": __version__, "backend": "gufo",
                "asr_model": args.asr_model, "inference_endpoint": endpoint,
                "configured_revision": revision, "observed_revision": observed_revision,
                "source": source, "audio_seconds": duration, "qualified": qualified,
                "all_inference_gpu_backed": gpu_backed,
                "inference_provenance": value.get("inference_provenance"),
                "segment_timestamp_source": value.get("segment_timestamp_source"),
                "word_timestamp_source": value.get("word_timestamp_source"),
                "transcript_granularity": transcript_granularity(value),
                "rich_event_policy": RICH_EVENT_POLICY,
                "non_speech_event_count": sum(row.get("text", "").strip() in NON_SPEECH_EVENTS
                                               for row in value.get("segments", [])),
                "review_reasons": reasons, "http": cached["http"],
                "point_timestamp_words": point_words,
                "raw_decoder_text_available": raw_available,
                "lexical_output_empty": lexical_empty,
                "structured_payload_sha256": structured_payload_sha256(payload)}
    granularity = transcript_granularity(value)
    transcript = ["# Call transcript", "", f"Gufo model: `{args.asr_model}`. "
                  + ("Verified GPU execution." if gpu_backed else "Candidate: GPU execution remains unverified."), "",
                  ("The timed transcript uses anonymous model speaker labels and native utterance timestamps. "
                   "Word timestamps are unavailable; no word times are inferred."
                   if granularity == "utterance" else
                   "The timed transcript uses anonymous acoustic speaker labels. Consecutive words with the same label "
                   "are grouped for readability; their exact times and overlapping acoustic activity remain in `transcript.json`."), "",
                  "## Timed transcript", ""]
    for row in readable_word_turns(value.get("words", [])):
        speaker = row["speaker"]
        label = "Speaker unavailable" if speaker is None else (
            "Acoustic " + speaker if speaker.startswith("slot:") else "Acoustic speaker " + speaker
        )
        transcript.extend([f"**[{format_time(row['start'])}–{format_time(row['end'])}] "
                           f"{label}:** {' '.join(row['words'])}", ""])
    if granularity == "utterance":
        for row in value["segments"]:
            speaker = known_speaker(row.get("speaker"))
            label = ("Sound event" if row["text"].strip() in NON_SPEECH_EVENTS else
                     "Speaker unavailable" if speaker is None else "Model speaker " + speaker)
            transcript.extend([f"**[{format_time(row['start'])}–{format_time(row['end'])}] "
                               f"{label}:** {row['text']}", ""])
    elif not value.get("words"):
        transcript.extend(["_The model returned no lexical text._" if lexical_empty else
                           "_Word-aligned text is unavailable. The complete model text is retained below._", ""])
    if raw_available:
        appendix_text = value["raw_model_text"]
        transcript.extend(["## Raw model text (native decoder output)", "",
                           ("The native utterance speaker labels and timestamps are retained in the original model format below."
                            if granularity == "utterance" else
                            "Any `<spk:N>` tags below are decoder text labels. Their mapping to the acoustic labels above "
                            "has not been established."), ""])
    else:
        appendix_text = value["text"]
        transcript.extend(["## API transcript text", "",
                           "The model returned no lexical text; native raw decoder text is empty or unavailable." if lexical_empty else
                           "Native raw decoder text was not supplied. The API transcript text is retained below.", ""])
    raw_fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", appendix_text)), default=0))
    transcript.extend([raw_fence + "text", appendix_text, raw_fence, ""])
    review = ["# Call transcript review queue", "", "Source recordings and raw responses are unchanged.", ""]
    review.extend(["- " + reason for reason in reasons] or ["No model-reported completeness, alignment or GPU-provenance failures."])
    if point_words:
        review.extend(["", f"{point_words} aligned word(s) have point timestamps (start equals end). "
                       "These native alignment positions are retained exactly; no duration was invented."])
    if any(key in value for key in ("incomplete", "unaligned_words", "timestamp_failure_reason")):
        review.extend(["", "Alignment failures have no invented time range. Native gaps between speaker turns can be silence."])
    rendered = {name: "\n".join(lines).rstrip() + "\n"
                for name, lines in (("review-queue.md", review), ("transcript.md", transcript))}
    manifest["artifacts"] = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in rendered.items()}
    write_force = args.force
    if output == call_dir and not qualified:
        # A valid response can fail the quality/publication gate. Return its
        # review artifacts without touching any canonical lexical output.
        candidate = call_dir / "gufo-candidate"
        candidate_raw = candidate / "asr-raw"
        if candidate.is_symlink() or candidate_raw.is_symlink():
            raise RuntimeError("refusing a symlinked Gufo candidate directory")
        # Refuse the whole conflicting candidate before copying or rendering
        # anything, including when --force was intended for canonical output.
        for name, text in rendered.items():
            target = candidate / name
            if target.is_symlink() or (target.exists() and target.read_text() != text):
                raise RuntimeError(f"refusing different existing Gufo candidate: {target}")
        for target, expected in ((candidate_raw / "manifest.json", manifest),
                                 (candidate / "transcript.json", {**payload, "manifest": manifest})):
            if target.is_symlink() or (target.exists() and load_json(target) != expected):
                raise RuntimeError(f"refusing different existing Gufo candidate: {target}")
        _copy_candidate_evidence(raw_root, candidate_raw, cached)
        output, raw_root = candidate, candidate_raw
        write_force = False
    _write_once(raw_root / "manifest.json", manifest)
    # Check every existing final before publishing any lexical output. The
    # manifest hashes also let the NAS publisher reject an interrupted pair.
    for name, text in rendered.items():
        path = output / name
        if path.exists() and path.read_text() != text and not write_force:
            raise RuntimeError(f"refusing to overwrite existing file: {path}")
    _write_once(output / "transcript.json", {**payload, "manifest": manifest})
    for name, text in rendered.items():
        path = output / name
        if not path.exists() or path.read_text() != text:
            write_text_final(path, text, write_force)
    canonical = qualified and output == call_dir
    label = "qualified canonical" if canonical else "qualified candidate" if qualified else "candidate"
    print(f"call-diarize: wrote Gufo {label} artifacts: {output}", flush=True)
    # Exit0 is the dispatcher's permission to publish the canonical call.
    # Qualified research evidence is still a candidate, independent of whether
    # its directory was selected explicitly or by the manual default.
    return 0 if canonical else 2
