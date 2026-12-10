# REAX native Gufo comparison preparation

`fixtures.json` freezes 12 BANKING77 test rows and three historical D3
appliance requests before any REAX/native contender outputs are examined.
It is a small comparison, not a Decision Index result. The public examples
retain the official kit's request rendering and all 77 options. Ground truth
comes from the upstream BANKING77 category, not another model. The exact
source revision, hashes, CC BY 4.0 attribution and deterministic selection
algorithm are recorded in the fixture. The three historical requests exercise
Choice, Noul and Score; their subjective questions have no invented gold labels.
Their model-bearing canonical request hashes match the November 1 receipts.

Offline verification needs only Python's standard library:

```sh
python3 -m unittest discover -s tests/reax-decision -p 'test_*.py' -v
python3 tests/reax-decision/evaluate.py score /absolute/retained-run.json
```

When GPU ownership is explicitly released, run each contender on compute
through `runtime-test` against an already prepared **direct loopback benchmark
worker**. By default the client acquires the existing
`/var/tmp/gufo-unlimited-svg/gpu.lock` nonblocking; it opens the existing inode
and refuses when another process holds it. It rejects the production proxy
port and network endpoints. The client starts/stops no services and downloads
no weights. Output uses exclusive creation, retains raw replies and HTTP
failures, and records the exact fixture digest and supplied provenance.

```sh
fleet-exec strix-coordinator --cwd /absolute/staged/repository -- \
  /home/tom/.local/bin/runtime-test -- \
  python3 tests/reax-decision/evaluate.py run \
  --endpoint http://127.0.0.1:18800/v1/systemone --model d3-ultra \
  --provenance 'exact engine, checkpoint, precision, settings and launch receipt' \
  --output /absolute/retained/d3-run.json
```

If the worker controller already holds descriptor 9 for this exact lock,
pass `--gpu-lock-fd 9` to the client and inherit that descriptor. The client
checks its device/inode and uses the same open-file description. It does not
release the controller's lock on exit. No second independent `flock` is needed.

Run the same frozen requests against REAX reference and native Gufo when
those workers have been prepared and qualified. For model loading/inference,
the **launcher** must separately hold the same lock for its whole lifetime,
retain memory/service idle guards and use `runtime-test`'s explicit GPU-device
option. Use `--gpu-lock-fd` from that controller, or use the client's library
functions from the locked controller. This client
alone does not protect a worker's startup or loading. The native extension's
[manual qualification recipe](../../pkgs/gufo-extensions/reax/preparation/GPU-QUALIFICATION.md)
keeps the built Gufo worker and client inside one isolated, locked shell. Its
commands are prepared and unexecuted.

Missing, invalid and failed questions count as wrong in the labelled accuracy
denominator. Subjective historical fixtures contribute validation and timing
only. Repeats/cold-load timing, GPU memory, component logits, exact option
probability drift and REAX part coverage still need a locked controller and
GPU receipts. A successful CPU test does not establish model correctness.

For a full published index use the official scorer and unchanged suite from
`apolinario/decision-index` at
`25c6ec7b6b5f44a216c63c3a700de3a9c6d6699d` (MIT code). Its public 0.3 suite is
unchanged in board 0.4; private Full scores cannot be reproduced from public
fixtures. Do not extrapolate this 12-row subset to that score.

REAX 1.4 supports text Choice/Noul/Score. Existing D3 Box/Track behavior is
separate retained functionality and cannot be advertised for REAX. REAX
averages the three parts' **probabilities**, after their own templates,
readouts and temperatures. Partial coverage is part of the release contract,
especially beyond the two Gemma parts' 32,768-token capacity; record it rather
than truncating input or silently calling D3-only output full REAX.
