"""Candidate-bounded semantic cleanup through the fleet's local model server."""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable

from .pipeline import lexical_duplicate_target, load_json, write_json_exclusive


# Label -> served model id. The label names the evidence directory below
# asr-raw/cleanup/; the id is the one the local server answers to
# (lib/local-model.nix). Existing completed cleanups retain their evidence paths.
MODELS = {
    "local": "qwen3.8-flash-next",
}
CHAT_COMPLETIONS_PATH = "/v1/chat/completions"
ALLOWED_ACTIONS = {"keep", "duplicate", "unavailable"}
SYSTEM_PROMPT = """You make conservative, source-bounded transcript cleanup decisions.
Return one JSON object only. Never merge candidates, rewrite text, invent timestamps,
or alter the fixed speaker. Real speech and normal stutters must be kept. Mark a row
duplicate only when it clearly repeats a nearby earlier source; uncertainty means keep.
Rows already marked unavailable remain unavailable. Every candidate must receive exactly
one decision in input order.

Required shape:
{"shard_id":"000","decisions":[{"source_id":"near-...","action":"keep","duplicate_of":null,"reason":""}]}

action is exactly keep, duplicate, or unavailable. duplicate_of is an earlier source_id
only for duplicate; otherwise it is null. Do not add prose or Markdown fences."""


class CleanupShardFailure(RuntimeError):
    """A cleanup model exhausted its retry budget for one bounded shard."""

    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        super().__init__(str(report["error"]))


def chat_completions_url(value: str) -> str:
    """Accept the server base URL or its full chat-completions URL."""

    value = value.rstrip("/")
    if value.endswith(CHAT_COMPLETIONS_PATH):
        return value
    return value + CHAT_COMPLETIONS_PATH


def _models_url(endpoint: str) -> str:
    return chat_completions_url(endpoint)[: -len(CHAT_COMPLETIONS_PATH)] + "/v1/models"


def _http_json(
    url: str,
    payload: dict[str, Any] | None,
    timeout: int,
) -> dict[str, Any]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json", "X-Real-IP": "call-diarize"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url, data=body, headers=headers, method="GET" if body is None else "POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            value = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:2000]
        raise RuntimeError(f"inference server HTTP {exc.code} from {url}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
        raise RuntimeError(f"inference request failed for {url}: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"inference server returned a non-object from {url}")
    return value


def preflight_models(endpoint: str, timeout: int = 10) -> list[str]:
    response = _http_json(_models_url(endpoint), None, timeout)
    advertised = sorted(
        item["id"]
        for item in response.get("data", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    )
    missing = sorted(set(MODELS.values()) - set(advertised))
    if missing:
        raise RuntimeError(
            f"inference server does not advertise the cleanup model: {missing}"
        )
    return advertised


def extract_json_object(text: str, expected_ids: set[str]) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    for offset, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[offset:])
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict) or "decisions" not in value:
            continue
        accounted = {
            item.get("source_id")
            for item in value.get("decisions", [])
            if isinstance(item, dict) and isinstance(item.get("source_id"), str)
        }
        candidates.append((len(accounted & expected_ids), offset, value))
    if not candidates:
        raise ValueError("response contained no JSON object with decisions")
    return max(candidates, key=lambda candidate: (candidate[0], candidate[1]))[2]


def validate_decisions(
    value: dict[str, Any],
    shard: dict[str, Any],
    global_order: dict[str, int],
) -> list[dict[str, Any]]:
    shard_id = str(shard["shard_id"])
    if str(value.get("shard_id", "")).zfill(len(shard_id)) != shard_id:
        raise ValueError(
            f"wrong shard_id {value.get('shard_id')!r}; expected {shard_id}"
        )
    expected = [str(candidate["source_id"]) for candidate in shard["candidates"]]
    decisions = value.get("decisions")
    if not isinstance(decisions, list) or len(decisions) != len(expected):
        raise ValueError(
            f"expected {len(expected)} decisions, got {len(decisions or [])}"
        )
    actual = [
        item.get("source_id") if isinstance(item, dict) else None for item in decisions
    ]
    if actual != expected:
        raise ValueError(
            "decision IDs are missing, duplicated, invented, or out of order"
        )
    candidates_by_id = {
        str(candidate["source_id"]): candidate for candidate in shard["candidates"]
    }
    normalized: list[dict[str, Any]] = []
    for item, source_id in zip(decisions, expected, strict=True):
        action = item.get("action")
        duplicate_of = item.get("duplicate_of")
        if candidates_by_id[source_id].get("kind") == "unavailable":
            # Availability is fixed by deterministic ASR validation before cleanup.
            # A model cannot make this row removable, so its proposed action and
            # duplicate target carry no ordering invariant to validate.
            action = "unavailable"
            duplicate_of = None
        elif action not in ALLOWED_ACTIONS:
            raise ValueError(f"invalid action for {source_id}: {action!r}")
        elif action == "duplicate":
            if not isinstance(duplicate_of, str) or duplicate_of not in global_order:
                raise ValueError(
                    f"invalid duplicate target for {source_id}: {duplicate_of!r}"
                )
            if global_order[duplicate_of] >= global_order[source_id]:
                raise ValueError(f"duplicate target is not earlier for {source_id}")
        elif duplicate_of is not None:
            raise ValueError(f"non-duplicate decision has duplicate_of for {source_id}")
        normalized.append(
            {
                "source_id": source_id,
                "action": action,
                "duplicate_of": duplicate_of,
                "reason": str(item.get("reason") or "")[:500],
            }
        )
    return normalized


def _candidate_payload(shard: dict[str, Any]) -> dict[str, Any]:
    return {
        "shard_id": shard["shard_id"],
        "candidate_count": shard["candidate_count"],
        "previous_context": shard.get("previous_context"),
        "candidates": [
            {
                "source_id": candidate["source_id"],
                "speaker_fixed_by_channel": candidate["speaker"],
                "track": candidate["track"],
                "start": candidate["start"],
                "end": candidate["end"],
                "kind": candidate["kind"],
                "text": candidate["text"],
            }
            for candidate in shard["candidates"]
        ],
    }


def _content(response: dict[str, Any]) -> str:
    try:
        content = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("response lacks choices[0].message.content") from exc
    if not isinstance(content, str):
        raise ValueError("response content is not text")
    return content


def _next_attempt_number(output_dir: Path, shard_id: str) -> int:
    """Continue immutable retry evidence after an interrupted invocation."""

    if not output_dir.is_dir():
        return 1
    prefix = f"shard-{shard_id}.attempt-"
    numbers: list[int] = []
    for path in output_dir.iterdir():
        name = path.name
        if not name.startswith(prefix) or not name.endswith(".json"):
            continue
        suffix = name[len(prefix) : -len(".json")]
        if suffix.isdigit():
            numbers.append(int(suffix))
    return max(numbers, default=0) + 1


def run_model_shard(
    label: str,
    model: str,
    shard: dict[str, Any],
    raw_root: Path,
    endpoint: str,
    global_order: dict[str, int],
    timeout: int,
    retries: int = 3,
) -> list[dict[str, Any]]:
    output_dir = raw_root / "cleanup" / label
    final_path = output_dir / f"shard-{shard['shard_id']}.json"
    if final_path.exists():
        cached = load_json(final_path)
        if cached.get("model") != model:
            raise RuntimeError(f"cached cleanup model mismatch: {final_path}")
        return validate_decisions(cached["result"], shard, global_order)

    candidate_payload = _candidate_payload(shard)
    expected_ids = {str(item["source_id"]) for item in shard["candidates"]}
    correction = ""
    errors: list[str] = []
    first_attempt = _next_attempt_number(output_dir, str(shard["shard_id"]))
    for attempt in range(first_attempt, first_attempt + retries):
        user_text = json.dumps(
            candidate_payload, ensure_ascii=False, separators=(",", ":")
        )
        if correction:
            user_text += f"\nYour prior response was rejected: {correction}. Return a complete corrected object."
        request_payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_text},
            ],
            "temperature": 0,
            "top_p": 1,
            "seed": 0,
            # The server's token budget covers reasoning as well as the answer.
            # These are bounded, source-accounted decisions: thinking stays off
            # so the budget goes to the object itself.
            "max_tokens": 8192,
            "chat_template_kwargs": {"enable_thinking": False},
            # No response_format is sent: the prompt asks for JSON and
            # extract_json_object validates it, as it did on the old engine.
        }
        started = time.monotonic()
        try:
            response = _http_json(endpoint, request_payload, timeout)
            parsed = extract_json_object(_content(response), expected_ids)
            decisions = validate_decisions(parsed, shard, global_order)
            evidence = {
                "model": model,
                "shard_id": shard["shard_id"],
                "candidate_ids": [item["source_id"] for item in shard["candidates"]],
                "attempt": attempt,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "request": request_payload,
                "response": response,
                "result": {"shard_id": shard["shard_id"], "decisions": decisions},
            }
            write_json_exclusive(final_path, evidence)
            return decisions
        except Exception as exc:
            correction = str(exc)
            errors.append(correction)
            attempt_path = (
                output_dir / f"shard-{shard['shard_id']}.attempt-{attempt:02d}.json"
            )
            write_json_exclusive(
                attempt_path,
                {
                    "model": model,
                    "shard_id": shard["shard_id"],
                    "attempt": attempt,
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                    "error": correction,
                },
            )
    message = (
        f"{model} failed cleanup shard {shard['shard_id']} after {retries} attempts: "
        + " | ".join(errors)
    )
    raise CleanupShardFailure(
        {
            "schema": 1,
            "status": "cleanup-failed",
            "nonfatal": True,
            "fallback": "raw-asr",
            "label": label,
            "model": model,
            "shard_id": shard["shard_id"],
            "candidate_ids": [
                str(candidate["source_id"]) for candidate in shard["candidates"]
            ],
            "attempt_count": len(errors),
            "attempts": [
                {"attempt": first_attempt + index, "error": error}
                for index, error in enumerate(errors)
            ],
            "error": message,
        }
    )


def _cached_failure_report(
    label: str,
    model: str,
    shard: dict[str, Any],
    raw_root: Path,
) -> tuple[Path, dict[str, Any] | None]:
    path = raw_root / "cleanup" / label / f"shard-{shard['shard_id']}.failed.json"
    if not path.exists():
        return path, None
    report = load_json(path)
    expected_ids = [str(candidate["source_id"]) for candidate in shard["candidates"]]
    expected_path = str(path.relative_to(raw_root))
    if (
        not isinstance(report, dict)
        or report.get("status") != "cleanup-failed"
        or report.get("nonfatal") is not True
        or report.get("fallback") != "raw-asr"
        or report.get("label") != label
        or report.get("model") != model
        or str(report.get("shard_id")) != str(shard["shard_id"])
        or report.get("candidate_ids") != expected_ids
        or report.get("evidence_path") != expected_path
    ):
        raise RuntimeError(f"cached cleanup failure mismatch: {path}")
    return path, report


def _raw_fallback_decisions(
    shard: dict[str, Any], report: dict[str, Any]
) -> list[dict[str, Any]]:
    reason = (
        f"raw-ASR fallback after {report['label']} cleanup failed "
        f"shard {report['shard_id']}"
    )
    return [
        {
            "source_id": str(candidate["source_id"]),
            "action": (
                "unavailable" if candidate.get("kind") == "unavailable" else "keep"
            ),
            "duplicate_of": None,
            "reason": reason,
        }
        for candidate in shard["candidates"]
    ]


def run_cleanup(
    shards: Iterable[dict[str, Any]],
    rows: list[dict[str, Any]],
    raw_root: Path,
    endpoint: str,
    timeout: int,
) -> tuple[
    dict[str, dict[str, dict[str, Any]]],
    list[dict[str, Any]],
]:
    shard_list = list(shards)
    global_order = {str(row["source_id"]): index for index, row in enumerate(rows)}
    decisions_by_model: dict[str, dict[str, dict[str, Any]]] = {}
    failures: list[dict[str, Any]] = []
    for label, model in MODELS.items():
        by_id: dict[str, dict[str, Any]] = {}
        for shard in shard_list:
            print(
                f"cleanup {label} shard {shard['shard_id']} "
                f"({shard['candidate_count']} candidates)",
                flush=True,
            )
            failure_path, failure = _cached_failure_report(
                label, model, shard, raw_root
            )
            if failure is None:
                try:
                    model_decisions = run_model_shard(
                        label,
                        model,
                        shard,
                        raw_root,
                        endpoint,
                        global_order,
                        timeout,
                    )
                except CleanupShardFailure as exc:
                    failure = {
                        **exc.report,
                        "evidence_path": str(failure_path.relative_to(raw_root)),
                    }
                    write_json_exclusive(failure_path, failure)
            if failure is not None:
                failures.append(failure)
                print(
                    f"call-diarize: warning: cleanup {label} shard "
                    f"{shard['shard_id']} exhausted retries; using raw ASR",
                    flush=True,
                )
                model_decisions = _raw_fallback_decisions(shard, failure)
            for decision in model_decisions:
                by_id[decision["source_id"]] = decision
        if set(by_id) != set(global_order):
            raise RuntimeError(f"{model} did not account for every source candidate")
        decisions_by_model[label] = by_id
    return decisions_by_model, failures


def reduce_decisions(
    rows: list[dict[str, Any]],
    decisions: dict[str, dict[str, dict[str, Any]]],
    cleanup_failures: Iterable[dict[str, Any]] = (),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep by default; drop only a model duplicate decision plus lexical proof."""

    failures_by_source: dict[str, list[dict[str, Any]]] = {}
    for failure in cleanup_failures:
        summary = {
            "label": failure["label"],
            "model": failure["model"],
            "shard_id": str(failure["shard_id"]),
            "evidence_path": failure["evidence_path"],
        }
        for source_id in failure["candidate_ids"]:
            failures_by_source.setdefault(str(source_id), []).append(summary)

    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for row in rows:
        source_id = str(row["source_id"])
        row_decisions = {
            label: decisions[label][source_id] for label in MODELS
        }
        row_failures = failures_by_source.get(source_id, [])
        lexical_target = lexical_duplicate_target(row, kept)
        proven_duplicate = (
            not row_failures
            and row.get("kind") == "speech"
            and all(
                decision["action"] == "duplicate"
                for decision in row_decisions.values()
            )
            and lexical_target is not None
        )
        if proven_duplicate:
            dropped.append(
                {
                    **row,
                    "duplicate_of": lexical_target,
                    "drop_rule": "model duplicate decision plus deterministic lexical match",
                    "model_decisions": row_decisions,
                }
            )
        else:
            kept_row = {**row, "cleanup_decisions": row_decisions}
            if row_failures:
                kept_row["cleanup_failures"] = row_failures
            kept.append(kept_row)
    return kept, dropped
