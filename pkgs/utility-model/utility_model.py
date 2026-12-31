#!/usr/bin/env python3
"""Request-scoped owner for the local utility model.

The application-facing protocol is one OpenAI-compatible chat-completions
request on stdin and one response on stdout.  Callers may name only the stable
model ID ``utility``.  Nix supplies the endpoint of the fleet's local model
server and the concrete served model ID (modules/utility-model.nix, from
lib/local-model.nix).

Installed by the fleet profile, with strix-coordinator as the upstream. This
file forwards one request there and rewrites ``utility`` to the concrete served ID
on the way out and back; the server answers 404 to any other ID.  No lock and
no child process: llama-swap starts the server for inference and unloads it when idle,
so this wrapper only owns its bounded request.  It can still take minutes when
it lands while the unit is still cold-loading, or on a long generation, so the
default timeout below is generous on purpose.

The utility-model flake check imports this file by path as the module under test,
independently of which hosts install the wrapper.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import BinaryIO


STABLE_MODEL_ID = "utility"
MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_ENDPOINT = os.environ.get("LOCAL_MODEL_ENDPOINT", "")
CHAT_COMPLETIONS_PATH = "/v1/chat/completions"
# A request that arrives during the server's cold load can wait most of that
# load out before a single token is generated; leave room for the generation.
DEFAULT_TIMEOUT_SECONDS = 1200.0


class UtilityModelError(RuntimeError):
    """A bounded, user-facing utility-model failure."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run one request through the local utility model"
    )
    parser.add_argument(
        "--endpoint",
        default=DEFAULT_ENDPOINT,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--concrete-model",
        required=True,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--context-tokens",
        required=True,
        type=int,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=(
            "Total request timeout in seconds, cold load included "
            f"(default: {DEFAULT_TIMEOUT_SECONDS:.0f})"
        ),
    )
    return parser.parse_args(argv)


def load_request(stream: BinaryIO) -> dict[str, object]:
    raw = stream.read(MAX_REQUEST_BYTES + 1)
    if len(raw) > MAX_REQUEST_BYTES:
        raise UtilityModelError(
            f"utility request exceeds the {MAX_REQUEST_BYTES}-byte limit"
        )
    try:
        request = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UtilityModelError(f"utility request is not valid JSON: {exc}") from exc
    if not isinstance(request, dict):
        raise UtilityModelError("utility request must be a JSON object")
    if request.get("model") != STABLE_MODEL_ID:
        raise UtilityModelError(
            f'utility request must use model "{STABLE_MODEL_ID}"'
        )
    messages = request.get("messages")
    if not isinstance(messages, list) or not messages:
        raise UtilityModelError("utility request requires a non-empty messages array")
    if request.get("stream") not in (None, False):
        raise UtilityModelError("streaming utility requests are not supported")
    return request


def normalize_endpoint(endpoint: str) -> str:
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise UtilityModelError(
            f"utility endpoint must be an http(s) URL, got: {endpoint}"
        )
    return endpoint.rstrip("/")


def read_bounded(response: BinaryIO) -> bytes:
    body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise UtilityModelError(
            f"utility response exceeds the {MAX_RESPONSE_BYTES}-byte limit"
        )
    return body


def send_request(
    request: dict[str, object],
    concrete_model: str,
    endpoint: str,
    timeout: float,
) -> dict[str, object]:
    upstream_request = dict(request)
    upstream_request["model"] = concrete_model
    upstream_request["stream"] = False
    # Every consumer asks for a non-reasoning answer with the `think` flag.
    # The local model reasons by default and its token budget covers the
    # thinking, so an untranslated flag would spend the budget on
    # reasoning_content and hand back an empty answer: a silent failure for
    # both the drain's JSON and print's classifier.  The server honours
    # `chat_template_kwargs.enable_thinking` and ignores a top-level
    # `enable_thinking`, so translate here, the one place that knows the
    # concrete backend, and never leave the dead flag upstream.
    if upstream_request.pop("think", None) is False:
        kwargs = upstream_request.get("chat_template_kwargs")
        kwargs = dict(kwargs) if isinstance(kwargs, dict) else {}
        kwargs.setdefault("enable_thinking", False)
        upstream_request["chat_template_kwargs"] = kwargs
    encoded = json.dumps(
        upstream_request,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    http_request = urllib.request.Request(
        f"{endpoint}{CHAT_COMPLETIONS_PATH}",
        data=encoded,
        # llama-swap records this as the caller.
        headers={"Content-Type": "application/json", "X-Real-IP": "utility-model"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(http_request, timeout=timeout) as response:
            raw_response = read_bounded(response)
    except urllib.error.HTTPError as exc:
        detail = " ".join(exc.read(2048).decode("utf-8", errors="replace").split())
        raise UtilityModelError(
            f"the local model server returned HTTP {exc.code} for model "
            f"{concrete_model}: {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise UtilityModelError(
            f"the local model server at {endpoint} did not answer: {exc.reason}"
        ) from exc
    except TimeoutError as exc:
        raise UtilityModelError(
            f"the local model server at {endpoint} did not answer within {timeout:g}s; "
            f"it may still be cold-loading {concrete_model}"
        ) from exc
    except OSError as exc:
        raise UtilityModelError(
            f"utility request to {endpoint} failed: {exc}"
        ) from exc

    try:
        result = json.loads(raw_response)
        content = result["choices"][0]["message"]["content"]
    except (
        UnicodeDecodeError,
        json.JSONDecodeError,
        KeyError,
        IndexError,
        TypeError,
    ) as exc:
        raise UtilityModelError(
            f"the local model server returned a malformed chat response: {exc}"
        ) from exc
    if not isinstance(result, dict) or not isinstance(content, str):
        raise UtilityModelError("the local model server's chat response has no textual content")

    # Keep the concrete deployment behind the stable boundary in both directions.
    result["model"] = STABLE_MODEL_ID
    return result


def run_once(args: argparse.Namespace, request: dict[str, object]) -> dict[str, object]:
    if args.timeout <= 0:
        raise UtilityModelError("--timeout must be greater than zero")
    if args.context_tokens < 512:
        raise UtilityModelError("declared utility context must be at least 512 tokens")
    endpoint = normalize_endpoint(args.endpoint)
    return send_request(request, args.concrete_model, endpoint, args.timeout)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        request = load_request(sys.stdin.buffer)
        result = run_once(args, request)
        json.dump(result, sys.stdout, ensure_ascii=False, separators=(",", ":"))
        sys.stdout.write("\n")
        return 0
    except UtilityModelError as exc:
        print(f"utility-model: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
