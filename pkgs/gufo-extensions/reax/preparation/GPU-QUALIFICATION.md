# Future manual GPU qualification

These commands have **not** been run or queued. Use them only after the current
GPU owner releases the coordinator and the existing memory/idle guards permit
the experiment. A busy nonblocking lock means stop; do not wait or retry.

First compare component traces and calibrated probabilities against the pinned
reference, using the [reference preparation](reference/FUTURE-GPU-REFERENCE.md)
and retained boundary fixtures. Resolve normalization, RoPE, attention,
recurrence and trained-readout discrepancies before judging the full ensemble.
D3's converter deliberately permutes grouped HF value heads into tiled native
order; use [the recorded mapping](reference/native-layout.json). The baseline
uses BF16 stored U/D weights with FP16 intermediates and Karpo's original NVFP4
weights decoded to W4A16. It does not reproduce shipped U/D W8A8 or Karpo W4A4
activation arithmetic. The isolated NVFP4 candidate is not connected to it.

## Stage a fresh checkout on NAS

The original preparation worktree is temporary. Fetch the retained branch and
stage only the evaluator and extension preparation; keep GitHub credentials on
NAS. The immutable package and canonical profile below do not require a build.

```bash
git -C ~/dotfiles fetch origin prep/reax-native-gufo
git -C ~/dotfiles worktree add --detach /tmp/reax-gpu-qualification FETCH_HEAD
rsync -aR --exclude=__pycache__ \
  -e 'ssh -o ForwardAgent=no -o StrictHostKeyChecking=yes' \
  /tmp/reax-gpu-qualification/./tests/reax-decision \
  /tmp/reax-gpu-qualification/./pkgs/gufo-extensions/reax \
  strix-coordinator:/tmp/reax-gpu-qualification/
```

The latest package also supports explicit quantization candidates. Choose all
three corresponding values before starting the worker; keep the baseline as a
separate comparison. Relative profile names below live under
`/mnt/library/weights/reax-native-reference-fixtures/`.

| Profile filename | REAX_MODEL | REAX_PRECISION |
|---|---|---|
| `native-benchmark-unqualified.json` | `reax14-native-reference` | `sequential-16bit-reference` |
| `native-d3-q8-unqualified.json` | `reax14-native-d3-q8-candidate` | `sequential-d3-q8_0-candidate` |
| `native-ud-q8-unqualified.json` | `reax14-native-ud-q8-candidate` | `sequential-ud-q8_0-candidate` |

These policies remain unqualified; see [quantization details](../QUANTIZATION.md).
The default block below chooses the reference. For a candidate, replace its
`REAX_PROFILE`, `REAX_MODEL` and `REAX_PRECISION` assignments together.

## One isolated shell owns the complete worker lifetime

Set `REAX_RENDER_NODE` on NAS to the coordinator's selected Strix Halo
`/dev/dri/renderD<number>`, then enter this compute shell. `fleet-exec` forwards
stdin. Paste the following blocks into that same shell, one at a time.

```bash
: "${REAX_RENDER_NODE:?Set the selected Strix Halo render node on the coordinator}"
fleet-exec strix-coordinator --cwd /tmp/reax-gpu-qualification -- \
  /home/tom/.local/bin/runtime-test --allow-gpu "$REAX_RENDER_NODE" -- \
  bash --noprofile --norc
```

Open and lock the existing file **inside** isolation, before starting Gufo.
`runtime-test` uses bubblewrap without FD preservation, so an outer shell's FD9
must not be assumed to survive it. Gufo and the evaluator below inherit this
inner shell's FD9. The evaluator duplicates it, verifies its device/inode and
reuses the same open-file description; it does not unlock the controller.

```bash
test -f /var/tmp/gufo-unlimited-svg/gpu.lock || exit 1
exec 9<>/var/tmp/gufo-unlimited-svg/gpu.lock
flock --exclusive --nonblock 9 || exit 1
REAX_BIN=/nix/store/v35scyj8adc4py26ja27xmvbm949vkmy-gufo-with-extensions-0.41.0/bin/gufo
REAX_PROFILE=/mnt/library/weights/reax-native-reference-fixtures/native-benchmark-unqualified.json
REAX_MODEL=reax14-native-reference
REAX_PRECISION=sequential-16bit-reference
REAX_OUT=/tmp/reax-qualification-$(date -u +%Y%m%dT%H%M%SZ)
mkdir "$REAX_OUT"
env -u GUFO_EXTENSIONS_DIR -u GUFO_SDK_DIR "$REAX_BIN" serve decision \
  --model "$REAX_PROFILE" --served-model-name "$REAX_MODEL" \
  --host 127.0.0.1 --port 18814 --context 32768 --max-connections 1 \
  >"$REAX_OUT/server.log" 2>&1 &
REAX_WORKER_PID=$!
```

Use the native readiness endpoint manually. If it is not ready, inspect the
log and worker status before continuing. Readiness validates startup; the
member backbones load lazily on the first decision request. Port 18814 is a
private benchmark listener, separate from production 8731.

```bash
curl --fail --silent --show-error http://127.0.0.1:18814/ready
```

After component parity is satisfactory and readiness reports the intended
model, run the frozen full-ensemble comparison in this **same shell**:

```bash
python3 tests/reax-decision/evaluate.py run \
  --endpoint http://127.0.0.1:18814/v1/systemone \
  --model "$REAX_MODEL" --gpu-lock-fd 9 \
  --provenance "Gufo 06aea4c2a05a199eb053e10a14ec6ee4b858673f; module SHA256 c70b22ec62b2f094cac59811688512800879946f640f8172bbb78335400037f9; REAX 5fe7ccea482bc7d63c65296eae1df5763ce04564; profile=$REAX_PROFILE; context32768; precision=$REAX_PRECISION; qualified=false" \
  --output "$REAX_OUT/ensemble.json"
```

Inspect raw replies as well as the summary: require `provenance.coverage="all"`,
all three part statuses `used`, and equal thirds in `weights_used`. A partial
response is not full-ensemble evidence. The 12 labelled BANKING77 examples are
a frozen small comparison, not the official Decision Index. Record component
logit/probability drift, failures, memory and cold-load timing separately.

Stop and **wait for this worker** before closing FD9 or leaving the shell.
Keep its log and nonzero exit status visible; no service restart is involved.

```bash
kill -TERM "$REAX_WORKER_PID"
wait "$REAX_WORKER_PID"
REAX_WORKER_STATUS=$?
printf 'Gufo worker exit status: %s\n' "$REAX_WORKER_STATUS"
exec 9>&-
exit "$REAX_WORKER_STATUS"
```

## Verified command contracts

Gufo pin `06aea4c2a05a199eb053e10a14ec6ee4b858673f` declares
`serve decision --model`, `--context` and `--served-model-name` in
[`decision.rs`](https://github.com/gufo-org/gufo/blob/06aea4c2a05a199eb053e10a14ec6ee4b858673f/src/cli/dispatch/src/serve/decision.rs).
Its shared [`serve` parser](https://github.com/gufo-org/gufo/blob/06aea4c2a05a199eb053e10a14ec6ee4b858673f/src/cli/dispatch/src/serve/mod.rs)
accepts `--host`, `--port` and `--max-connections` on either side of the modality.
Decision serving does not register `--sessions`. Its native
[`/ready` and `/v1/systemone` routes](https://github.com/gufo-org/gufo/blob/06aea4c2a05a199eb053e10a14ec6ee4b858673f/src/serving/api/api_routes.cpp)
and SIGTERM draining path were checked in source. FD reuse is defined by
[`evaluate.py`](../../../../tests/reax-decision/evaluate.py), with explicit
same-inode and inherited-lock tests in its adjacent test file. No GPU command,
readiness request or benchmark in this document was executed during preparation.
