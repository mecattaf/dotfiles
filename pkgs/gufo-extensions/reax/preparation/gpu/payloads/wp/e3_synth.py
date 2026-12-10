#!/usr/bin/env python3
"""Synthetic long D3 request (made-up shipment ledger, no benchmark text).

usage: e3_synth.py LINES [--count TOKENIZER_JSON]
Prints the request JSON (one line). With --count, prints the token count of
the state text instead, using the given tokenizer.json.
"""
import json, sys

def state(lines):
    out = []
    for i in range(1, lines + 1):
        out.append(
            f"Ledger line {i}: crate C{(i * 37) % 1009:04d} moved from bay "
            f"{(i * 11) % 53} to bay {(i * 7) % 47}, weight {(i * 13) % 911} kg, "
            f"status {'held for inspection' if i % 9 == 0 else 'cleared'}.")
    return "\n".join(out)

def request(lines):
    return {
        "state": state(lines),
        "questions": {
            "route": {
                "type": "choice",
                "instructions": "Is any crate in this ledger held for inspection?",
                "criteria": {"held": "At least one crate is held.",
                             "clear": "Every crate is cleared."},
            }
        },
    }

if __name__ == "__main__":
    n = int(sys.argv[1])
    if len(sys.argv) > 3 and sys.argv[2] == "--count":
        from tokenizers import Tokenizer
        tok = Tokenizer.from_file(sys.argv[3])
        print(len(tok.encode(state(n), add_special_tokens=False).ids))
    else:
        print(json.dumps(request(n), ensure_ascii=False))
