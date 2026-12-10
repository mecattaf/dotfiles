#!/usr/bin/env python3
"""E1: synthetic long-context Gemma requests (no benchmark text).

usage: e1_synth.py N_WORDS [N_WORDS ...] > synth.jsonl
Prints {id: "synth-<N_WORDS>", request} lines: a seeded word stream (one
sentence per 12 words) and one 3-way choice question. With the REAX 1.4 Gemma
tokenizer and decision config, synth-30098 encodes to exactly 32,768 tokens
(S2's gemma_token_count_probe); synth-5000 to 5,578. Stdlib only.
"""
import json, random, sys

WORDS = ("river stone garden window market ladder signal copper meadow lantern harbor pencil orchard "
         "bridge candle forest valley engine mirror basket thunder silver castle feather planet "
         "compass blanket rocket island pepper marble violin canyon tunnel saddle orange velvet").split()


def text(n_words, seed=1210):
    rnd = random.Random(seed)
    out = []
    for i in range(n_words):
        out.append(rnd.choice(WORDS))
        if i % 12 == 11:
            out[-1] += "."
    return " ".join(out)


def request(n_words):
    return {"state": "Synthetic long-context memory probe for the REAX Gemma pass (no benchmark text). "
                     + text(n_words),
            "questions": {"route": {"type": "choice",
                                    "instructions": "Which word appears most often in the text?",
                                    "criteria": {"river": "The word river", "stone": "The word stone",
                                                 "garden": "The word garden"}}}}


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        n = int(arg)
        print(json.dumps({"id": "synth-%d" % n, "request": request(n)}))
