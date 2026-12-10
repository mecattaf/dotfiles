#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline REAX-1.4 mixer, official-mix replay and probe differential (stdlib only).

Two mixers share one interface:

* ``mix_python``: a Python port of the pinned upstream torch-free mixture
  (reax14_core.mix / answer_of at 2cccfee6) including the coverage rule.
* ``NativeProbe``: the already validated C++ core (``reax_core_probe``), the
  same ``reax::Mix`` / ``reax::Answer`` the Gufo provider runs.

Coverage rule: a part that does not support a request is absent
(coverage "partial"); the weights of the used parts are renormalized, and the
mixture is the weighted mean of the used parts only. No parts means refusal.

Subcommands:  replay | differential | mix
"""
import argparse
import gzip
import hashlib
import json
import math
import os
import random
import subprocess
import sys
import threading
import time

NOUL_KEYS = ("false", "true")
PARTS = ("utopia", "karpo", "d3u")
NORM_TOL = 0.01


def canonical_keys(question):
    kind = question.get("type")
    if kind == "choice":
        return list(question["criteria"])
    if kind == "score":
        return [str(i) for i in range(len(question["criteria"]))]
    if kind == "noul":
        return list(NOUL_KEYS)
    raise ValueError("unsupported question type %r" % (kind,))


def check_distribution(part, qid, keys, dist):
    values = [float(dist[k]) for k in keys]
    if any(not math.isfinite(v) or v < 0 or v > 1 + 1e-6 for v in values):
        raise ValueError("part %s question %r: invalid option probability" % (part, qid))
    total = math.fsum(values)
    if total <= 0 or abs(total - 1) > NORM_TOL:
        raise ValueError("part %s question %r: probabilities sum to %r" % (part, qid, total))
    return {k: v / total for k, v in zip(keys, values)}


def answer_of(question, dist):
    kind = question["type"]
    if kind == "noul":
        return {"type": "noul", "noul": dist["true"]}
    out = {"type": kind, "probabilities": dist}
    if kind == "choice":
        out["choice"] = max(sorted(dist), key=dist.get)  # lexical tie-break
    else:
        out["score"] = math.fsum(int(k) * v for k, v in dist.items())
    return out


def renormalized_weights(weights, used):
    """Coverage rule: weights over the used parts, summing to one."""
    names = [n for n in weights if n in used]
    if not names:
        raise ValueError("no supported members; input is never truncated")
    total = math.fsum(weights[n] for n in names)
    return {n: weights[n] / total for n in names}


def mix_python(questions, part_probs, weights):
    """questions {qid: question}; part_probs {part: {qid: {key: p}}}; weights {part: w}."""
    used = renormalized_weights(weights, set(part_probs))
    answers = {}
    for qid, q in questions.items():
        keys = canonical_keys(q)
        acc = {k: 0.0 for k in keys}
        per = []
        for n, w in used.items():
            d = check_distribution(n, qid, keys, part_probs[n][qid])
            per.append((w, d))
        p = {k: math.fsum(w * d[k] for w, d in per) for k in keys}
        s = math.fsum(p.values())
        answers[qid] = answer_of(q, {k: v / s for k, v in p.items()})
    return answers


class NativeProbe:
    """Streams cases through the C++ probe: {"request","parts":[{name,weight,distributions}]}."""

    def __init__(self, probe, argv_prefix=()):
        self.proc = subprocess.Popen(list(argv_prefix) + [probe], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, bufsize=1 << 20)

    def run(self, cases):
        """Yield one parsed output object per case; writer thread avoids pipe deadlock."""
        def feed():
            try:
                for c in cases:
                    self.proc.stdin.write(json.dumps(c, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except BrokenPipeError:
                pass
        t = threading.Thread(target=feed, daemon=True)
        t.start()
        for _ in range(len(cases)):
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("probe closed its output early")
            yield json.loads(line)
        t.join()

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        return self.proc.wait()


def native_case(request, part_probs, weights):
    return {"request": request,
            "parts": [{"name": n, "weight": weights[n], "distributions": part_probs[n]} for n in part_probs]}


# ---------------------------------------------------------------------------------------------- comparison of answers
def diff_answers(expected, got, tol=1e-9):
    """Return (max_abs_error, [mismatch strings]) between two answers dicts (official vs mixer)."""
    errs = []
    worst = 0.0
    if set(expected) != set(got):
        return worst, ["question ids differ"]
    for qid, e in expected.items():
        g = got[qid]
        if e.get("type") != g.get("type"):
            errs.append("%s: type %r != %r" % (qid, e.get("type"), g.get("type")))
            continue
        if "choice" in e and e["choice"] != g.get("choice"):
            errs.append("%s: choice %r != %r" % (qid, e["choice"], g.get("choice")))
        for field in ("score", "noul"):
            if field in e:
                if field not in g:
                    errs.append("%s: missing %s" % (qid, field))
                    continue
                d = abs(e[field] - g[field])
                worst = max(worst, d)
                if not d <= tol:
                    errs.append("%s: %s delta %.3g" % (qid, field, d))
            elif field in g:
                errs.append("%s: unexpected %s" % (qid, field))
        ep, gp = e.get("probabilities"), g.get("probabilities")
        if (ep is None) != (gp is None):
            errs.append("%s: probabilities present on one side only" % qid)
        elif ep is not None:
            if set(ep) != set(gp):
                errs.append("%s: option keys differ" % qid)
            else:
                for k, v in ep.items():
                    d = abs(v - gp[k])
                    worst = max(worst, d)
                    if not d <= tol:
                        errs.append("%s: p[%s] delta %.3g" % (qid, k, d))
    return worst, errs


def questions_of(payload):
    return payload["questions"]


def open_rows(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def sha256_file(path, chunk=1 << 22):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def row_inputs(row):
    raw = row["raw_output"]
    pp = raw.get("part_probabilities") or {}
    wu = raw["weights_used"]
    return pp, wu, raw


def replay(rows_path, probe, out, batch=200, limit=0, tol=1e-9, max_listed=200, progress=True):
    """Feed official part_probabilities and weights_used through the native core and the Python port."""
    st = {"rows": 0, "status_not_ok": 0, "coverage": {}, "mismatch_rows": 0, "mismatches": [],
          "max_abs_probability_error_native": 0.0, "max_abs_probability_error_python": 0.0,
          "max_abs_native_vs_python": 0.0, "ties": 0, "tie_choice_mismatches": 0,
          "python_mismatch_rows": 0, "weights_rule_mismatch_rows": 0, "weights_rule_examples": [],
          "partial_rows": 0, "partial_rows_mismatched": 0, "questions": 0,
          "by_dataset": {}, "probe_errors": 0}
    native = NativeProbe(probe)
    t0 = time.time()
    buf = []

    def flush():
        if not buf:
            return
        cases = [native_case(r["payload"], pp, wu) for r, pp, wu in buf]
        outs = list(native.run(cases))
        for (r, pp, wu), o in zip(buf, outs):
            st["rows"] += 1
            raw = r["raw_output"]
            cov = raw.get("coverage")
            st["coverage"][cov] = st["coverage"].get(cov, 0) + 1
            ds = st["by_dataset"].setdefault(r.get("dataset", "?"), {"rows": 0, "mismatch_rows": 0})
            ds["rows"] += 1
            official = r["response"]["answers"]
            st["questions"] += len(official)
            bad = []
            if "error" in o:
                st["probe_errors"] += 1
                bad.append("native probe error: " + str(o["error"])[:200])
                nat = {}
            else:
                nat = o["answers"]
                worst, errs = diff_answers(official, nat, tol)
                st["max_abs_probability_error_native"] = max(st["max_abs_probability_error_native"], worst)
                bad += ["native " + e for e in errs]
            qs = questions_of(r["payload"])
            try:
                # The released engine runs equal configured weights; the replayed weights are the official ones.
                py = mix_python(qs, pp, wu)
                worst, errs = diff_answers(official, py, tol)
                st["max_abs_probability_error_python"] = max(st["max_abs_probability_error_python"], worst)
                if errs:
                    st["python_mismatch_rows"] += 1
                if nat:
                    w2, _ = diff_answers(py, nat, tol)
                    st["max_abs_native_vs_python"] = max(st["max_abs_native_vs_python"], w2)
                bad += ["python " + e for e in errs]
            except Exception as e:  # report, do not hide
                bad.append("python port raised: %s" % e)
            # coverage rule: weights_used must be weights_config renormalized over the used parts
            try:
                exp_w = renormalized_weights(raw["weights_config"], set(pp))
                if any(abs(exp_w[n] - wu[n]) > 1e-12 for n in exp_w) or set(exp_w) != set(wu):
                    st["weights_rule_mismatch_rows"] += 1
                    if len(st["weights_rule_examples"]) < 10:
                        st["weights_rule_examples"].append({"run_id": r["run_id"], "expected": exp_w, "official": wu})
            except Exception as e:
                st["weights_rule_mismatch_rows"] += 1
            for qid, a in official.items():
                if a.get("type") == "choice":
                    p = a["probabilities"]
                    top = max(p.values())
                    if sum(1 for v in p.values() if v == top) > 1:
                        st["ties"] += 1
                        if nat and nat.get(qid, {}).get("choice") != a["choice"]:
                            st["tie_choice_mismatches"] += 1
            if cov != "all":
                st["partial_rows"] += 1
            if bad:
                st["mismatch_rows"] += 1
                ds["mismatch_rows"] += 1
                if cov != "all":
                    st["partial_rows_mismatched"] += 1
                if len(st["mismatches"]) < max_listed:
                    st["mismatches"].append({"run_id": r["run_id"], "coverage": cov, "details": bad[:8]})
        buf.clear()
        if progress:
            print("replayed %d rows (%.0fs)" % (st["rows"], time.time() - t0), file=sys.stderr, flush=True)

    for r in open_rows(rows_path):
        if r.get("status") != "ok" or "response" not in r or not r.get("raw_output"):
            st["status_not_ok"] += 1
            continue
        pp, wu, _ = row_inputs(r)
        buf.append((r, pp, wu))
        if len(buf) >= batch:
            flush()
        if limit and st["rows"] + len(buf) >= limit:
            break
    flush()
    st["probe_exit"] = native.close()
    st["tolerance"] = tol
    st["seconds"] = round(time.time() - t0, 1)
    return st


# ---------------------------------------------------------------------------------------------- differential
def differential_cases(seed=632114, n=160):
    """The same 160 cases as tests/differential_core.py (seed 632114)."""
    rng = random.Random(seed)
    cases = []
    for i in range(n):
        k = 2 + i % 13
        keys = ["z", "a"] + ["key%d" % j for j in range(2, k)]
        question = {"type": ["choice", "noul", "score"][i % 3]}
        if question["type"] == "choice":
            question["criteria"] = {x: x for x in keys}
        elif question["type"] == "score":
            question["criteria"] = [str(j) for j in range(k)]
        ck = canonical_keys(question)
        parts = []
        for name in ["utopia", "karpo", "d3u"][:1 + i % 3]:
            raw = [rng.random() for _ in ck]
            if i % 17 == 0:
                raw = [1.0] * len(ck)
            dist = {x: v / math.fsum(raw) for x, v in zip(ck, raw)}
            parts.append({"name": name, "weight": 1.0 if i % 2 else rng.uniform(.1, 2), "distributions": {"q": dist}})
        cases.append({"request": {"state": "fixed CPU comparison", "questions": {"q": question}}, "parts": parts})
    return cases


def differential(probe, upstream=None):
    cases = differential_cases()
    native = NativeProbe(probe)
    outs = list(native.run(cases))
    native.close()
    worst = 0.0
    up = None
    if upstream:
        import importlib.util
        spec = importlib.util.spec_from_file_location("reax14_upstream", upstream)
        up = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = up
        spec.loader.exec_module(up)
    worst_up = 0.0
    for c, o in zip(cases, outs):
        qs = c["request"]["questions"]
        pp = {p["name"]: p["distributions"] for p in c["parts"]}
        w = {p["name"]: p["weight"] for p in c["parts"]}
        py = mix_python(qs, pp, w)
        d, errs = diff_answers(py, o["answers"], 1e-12)
        assert not errs, errs
        worst = max(worst, d)
        if up is not None:
            e = up.mix(qs, pp, w)
            d, errs = diff_answers(e, py, 1e-12)
            assert not errs, errs
            worst_up = max(worst_up, d)
    return {"cases": len(cases), "python_vs_native_max_abs_error": worst,
            "python_vs_upstream_max_abs_error": worst_up if up is not None else None, "pass": True}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("--results", required=True, help="published results.jsonl.gz")
    r.add_argument("--probe", required=True, help="path to reax_core_probe")
    r.add_argument("--out", required=True)
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--batch", type=int, default=200)
    d = sub.add_parser("differential")
    d.add_argument("--probe", required=True)
    d.add_argument("--upstream")
    m = sub.add_parser("mix", help="mix component outputs offline: JSONL of {request, part_probabilities, [weights]}")
    m.add_argument("--input", required=True)
    m.add_argument("--probe", help="use the native probe instead of the Python port")
    a = ap.parse_args(argv)
    if a.cmd == "replay":
        res = replay(a.results, a.probe, a.out, batch=a.batch, limit=a.limit)
        res["input"] = {"path": os.path.basename(a.results), "bytes": os.path.getsize(a.results),
                        "sha256": sha256_file(a.results)}
        res["probe"] = {"path": a.probe, "sha256": sha256_file(a.probe)}
        res["pass"] = (res["mismatch_rows"] == 0 and res["probe_errors"] == 0 and res["probe_exit"] == 0)
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1, sort_keys=True)
            f.write("\n")
        print(json.dumps({k: v for k, v in res.items() if k not in ("mismatches", "by_dataset")}, indent=1))
        return 0 if res["pass"] else 1
    if a.cmd == "differential":
        res = differential(a.probe, a.upstream)
        print(json.dumps(res))
        return 0
    if a.cmd == "mix":
        for line in open_rows(a.input):
            qs = line["request"]["questions"]
            pp = line["part_probabilities"]
            w = line.get("weights") or {n: 1.0 for n in pp}
            print(json.dumps({"answers": mix_python(qs, pp, w), "weights_used": renormalized_weights(w, set(pp))}))
        return 0


if __name__ == "__main__":
    sys.exit(main())
