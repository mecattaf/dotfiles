#!/usr/bin/env bash
# E5 integration GPU payload: one `gufo serve decision` worker on the loopback
# and a few POST /v1/systemone requests through it, in one kit job.
# Env EXT = module directory, MODEL = the official release directory or an
# absolute development profile, MODEL_ID = served model name, REQUESTS =
# absolute {id, request} JSONL. Optional CONTEXT (8192), TAG (serve), PORT (18815).
# The first request is sent again at the end (the weights must not reload).
set -uo pipefail
OUT=${1:?out dir}; Q=/tmp/reax-gpu-qualification
: "${EXT:?module directory}" "${MODEL:?}" "${MODEL_ID:?}" "${REQUESTS:?}"
CTX=${CONTEXT:-8192}; TAG=${TAG:-serve}; PORT=${PORT:-18815}
case "$TAG" in *[!A-Za-z0-9._-]*|"") echo "bad tag"; exit 2;; esac
GUFO=/nix/store/5gqb652kxmykq15nz050rpbhpxkidm40-gufo-0.41.0/bin/gufo
PY=/etc/profiles/per-user/tom/bin/python3
unset GUFO_SDK_DIR REAX_TRACE_DIR
echo "serve start $(date -u +%T) $(date +%s.%3N) tag=$TAG ext=$EXT model=$MODEL id=$MODEL_ID context=$CTX port=$PORT"
GUFO_EXTENSIONS_DIR=$EXT "$GUFO" serve decision --model "$MODEL" --served-model-name "$MODEL_ID" \
  --host 127.0.0.1 --port "$PORT" --context "$CTX" --max-connections 1 >"$OUT/$TAG.server.log" 2>&1 &
S=$!
"$PY" -I "$Q/run/payloads/wp/e5_serve_client.py" --base "http://127.0.0.1:$PORT" --model "$MODEL_ID" \
  --requests "$REQUESTS" --out "$OUT/$TAG.results.jsonl" --server-pid "$S" --ready-timeout 300; RC=$?
kill -TERM "$S" 2>/dev/null; wait "$S"; WRC=$?
echo "serve end $(date -u +%T) $(date +%s.%3N) client_rc=$RC worker_exit=$WRC"
exit $RC
