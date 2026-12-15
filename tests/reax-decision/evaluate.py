"""Bounded shared System One comparison; no model lifecycle or download actions.

Run only on compute through runtime-test once the existing GPU lock is free.
Offline scoring includes failed/missing answers as wrong; public subset accuracy
is not the official Decision Index. Subjective historical fixtures are unscored.
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import statistics
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

GPU_LOCK = Path("/var/tmp/gufo-unlimited-svg/gpu.lock")


@contextmanager
def gpu_lock(inherited_fd=None, path=GPU_LOCK):
    """Reuse a controller's open lock description or acquire the existing file.

    The controller must lock before loading a worker. Duplicating its inherited
    descriptor keeps that lock instead of independently locking against it.
    """
    lock = path.open("r+") if inherited_fd is None else os.fdopen(os.dup(inherited_fd), "r+")
    with lock:
        expected, actual = path.stat(), os.fstat(lock.fileno())
        if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
            raise RuntimeError("GPU lock descriptor belongs to a different file")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield lock


def check_endpoint(endpoint):
    url = urlsplit(endpoint)
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or url.port is None or url.port == 8731 or url.path != "/v1/systemone"
            or url.query or url.fragment or url.username or url.password):
        raise ValueError("Use a direct loopback benchmark worker /v1/systemone URL, not the production proxy")


def digest(value):
    # Preserve insertion order: option order is part of the inference contract.
    return hashlib.sha256(json.dumps(value, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def distribution(question, answer):
    if answer.get("type") != question["type"] or "error" in answer:
        raise ValueError("failed/mismatched answer type")
    kind = question["type"]
    if kind == "noul":
        value = answer["noul"]
        probs = {"false": 1 - value, "true": value}
    else:
        keys = (list(question["criteria"]) if kind == "choice"
                else [str(i) for i in range(len(question["criteria"]))])
        probs = answer["probabilities"]
        if set(probs) != set(keys):
            raise ValueError("missing or extra probability keys")
    if any(type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1
           for p in probs.values()) or abs(math.fsum(probs.values()) - 1) > 1e-5:
        raise ValueError("invalid probability distribution")
    if kind == "choice":
        if answer.get("choice") not in probs or probs[answer["choice"]] != max(probs.values()):
            raise ValueError("reported choice is not a maximum")
    elif kind == "score":
        value = answer.get("score")
        expected = math.fsum(int(k) * p for k, p in probs.items())
        if type(value) not in (int, float) or not math.isfinite(value) or abs(value - expected) > 1e-5:
            raise ValueError("score is not expected option index")
    elif kind != "noul":
        raise ValueError("unsupported question type")
    return probs


def validate(request, response):
    questions = request["questions"]
    if set(response.get("answers", {})) != set(questions):
        raise ValueError("missing or extra question keys")
    return {k: distribution(q, response["answers"][k]) for k, q in questions.items()}


def summarize(fixtures, rows):
    by_id = {}
    for row in rows:
        if row["id"] in by_id:
            raise ValueError("duplicate fixture result")
        by_id[row["id"]] = row
    fixture_ids = {f["id"] for f in fixtures}
    if set(by_id) - fixture_ids:
        raise ValueError("unknown fixture result")
    correct = answered = labelled = valid_count = 0
    latencies = []
    failures = []
    for fixture in fixtures:
        row = by_id.get(fixture["id"])
        valid = False
        reason = "missing"
        if row:
            if row.get("request_sha256") != digest(fixture["request"]):
                raise ValueError("result belongs to a different request")
            reason = row.get("error", "")
            if row.get("status") == "ok":
                try:
                    validate(fixture["request"], row["response"])
                    valid = True
                except (KeyError, ValueError, TypeError) as error:
                    reason = str(error)
        if valid:
            valid_count += 1
            latencies.append(row["latency_seconds"])
        else:
            failures.append({"id": fixture["id"], "reason": reason})
        for key, gold in fixture["expected"].items():
            labelled += 1
            if valid:
                answered += 1
                correct += row["response"]["answers"][key]["choice"] == gold
    return {"requests": len(fixtures), "valid_requests": valid_count,
            "failures": failures, "labelled_questions": labelled,
            "answered_labelled_questions": answered, "correct": correct,
            "accuracy_unanswered_wrong": correct / labelled if labelled else None,
            "answered_only_accuracy": correct / answered if answered else None,
            "successful_request_median_seconds": statistics.median(latencies) if latencies else None,
            "limits": "Small public BANKING77 subset; not the official Decision Index or a broad quality claim."}


def run(fixtures, endpoint, model, output, provenance, fixture_sha256, lock_fd=None):
    check_endpoint(endpoint)
    if socket.gethostname() != "strix-coordinator":
        raise RuntimeError("Inference runs only on strix-coordinator via runtime-test")
    # Open an existing inode; creating a different lock would bypass the owner.
    with gpu_lock(lock_fd):
        report = {"schema": "reax-decision-run/1", "created": datetime.now(timezone.utc).isoformat(),
                  "endpoint": endpoint, "model": model, "provenance": provenance,
                  "fixture_sha256": fixture_sha256, "gpu_lock": str(GPU_LOCK), "rows": []}
        # Exclusive creation protects retained evidence from accidental overwrite.
        with output.open("x") as target:
            try:
                for fixture in fixtures:
                    body = dict(fixture["request"], model=model)
                    row = {"id": fixture["id"], "request_sha256": digest(fixture["request"]),
                           "request": body}
                    start = time.perf_counter()
                    try:
                        req = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode(),
                                      headers={"Content-Type": "application/json"})
                        with urlopen(req, timeout=1800) as response:
                            row["http_status"] = response.status
                            row["raw_response"] = response.read().decode()
                        row["response"] = json.loads(row["raw_response"])
                        validate(fixture["request"], row["response"])
                        row["status"] = "ok"
                    except Exception as error:
                        if isinstance(error, HTTPError):
                            row["http_status"] = error.code
                            row["raw_response"] = error.read().decode(errors="replace")
                        row.update(status="error", error=repr(error))
                    row["latency_seconds"] = time.perf_counter() - start
                    report["rows"].append(row)
            finally:
                report["summary"] = summarize(fixtures, report["rows"])
                json.dump(report, target, indent=2, ensure_ascii=False)
                target.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=Path(__file__).with_name("fixtures.json"))
    sub = parser.add_subparsers(dest="command", required=True)
    execute = sub.add_parser("run")
    execute.add_argument("--endpoint", required=True, help="Full POST /v1/systemone URL, direct loopback benchmark worker")
    execute.add_argument("--model", required=True)
    execute.add_argument("--output", type=Path, required=True)
    execute.add_argument("--provenance", required=True, help="Exact engine/checkpoint/precision/config revisions")
    execute.add_argument("--gpu-lock-fd", type=int,
                         help="Inherit the worker controller's lifecycle lock descriptor")
    score = sub.add_parser("score")
    score.add_argument("result", type=Path)
    args = parser.parse_args()
    raw = args.fixtures.read_bytes()
    fixtures = json.loads(raw)["fixtures"]
    fixture_sha256 = hashlib.sha256(raw).hexdigest()
    if args.command == "run":
        run(fixtures, args.endpoint, args.model, args.output, args.provenance,
            fixture_sha256, args.gpu_lock_fd)
    else:
        report = json.loads(args.result.read_text())
        if report["fixture_sha256"] != fixture_sha256:
            parser.error("fixture bytes differ from the run")
        print(json.dumps(summarize(fixtures, report["rows"]), indent=2))


if __name__ == "__main__":
    main()
