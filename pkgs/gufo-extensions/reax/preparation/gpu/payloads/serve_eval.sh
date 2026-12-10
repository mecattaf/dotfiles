#!/usr/bin/env bash
# GPU payload: private serve worker on 127.0.0.1:18814 + frozen evaluator, same shell, fd 9 inherited.
# Env: PROFILE, MODEL_ID, PRECISION, GUFO (default as-built), CONTEXT (32768), PROVENANCE_EXTRA.
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification
: "${PROFILE:?}" "${MODEL_ID:?}" "${PRECISION:?}"
GUFO=${GUFO:-/nix/store/v35scyj8adc4py26ja27xmvbm949vkmy-gufo-with-extensions-0.41.0/bin/gufo}
CURL=${CURL:-/run/current-system/sw/bin/curl}; PYTHON3=${PYTHON3:-/etc/profiles/per-user/tom/bin/python3}
[ "$GUFO" = /nix/store/v35scyj8adc4py26ja27xmvbm949vkmy-gufo-with-extensions-0.41.0/bin/gufo ] && unset GUFO_EXTENSIONS_DIR GUFO_SDK_DIR
CTX=${CONTEXT:-32768}
"$GUFO" serve decision --model "$PROFILE" --served-model-name "$MODEL_ID" --host 127.0.0.1 --port 18814 \
  --context "$CTX" --max-connections 1 >"$OUT/server.log" 2>&1 &
W=$!
ok=0
for i in $(seq 120); do
  "$CURL" --fail --silent http://127.0.0.1:18814/ready >"$OUT/ready.json" 2>/dev/null && { ok=1; break; }
  kill -0 $W 2>/dev/null || break; sleep 2
done
RC=1
if [ $ok = 1 ]; then
  "$PYTHON3" "$Q/repo/tests/reax-decision/evaluate.py" run --endpoint http://127.0.0.1:18814/v1/systemone \
    --model "$MODEL_ID" --gpu-lock-fd 9 \
    --provenance "gufo $GUFO; release 5fe7ccea; profile=$PROFILE; context=$CTX; precision=$PRECISION; ${PROVENANCE_EXTRA:-}" \
    --output "$OUT/ensemble.json"
  RC=$?
else echo "worker never became ready" >&2; fi
kill -TERM $W 2>/dev/null; wait $W; WRC=$?
echo "worker exit $WRC; evaluator rc $RC" >&2
exit $RC
