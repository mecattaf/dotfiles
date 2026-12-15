set -uo pipefail
S=/tmp/reax-gpu-qualification/s2; Q=/tmp/reax-gpu-qualification/data; R=/mnt/library/weights/reax-1.4-release; M=/tmp/reax-model-prep
cd $S; mkdir -p out
cat $Q/smain.requests.jsonl $Q/m.requests.jsonl $Q/l.requests.jsonl $Q/extra.requests.jsonl > out/parity.requests.jsonl
wc -l out/parity.requests.jsonl
time bin/d3_token_count_probe $R/part-d3u/tokenizer.json $R/part-d3u/decision_config.json < out/parity.requests.jsonl > out/d3u.tokens.jsonl 2> out/d3u.err; echo d3 rc=$?
time bin/gemma_token_count_probe $M/karpo-vocab-only.gguf $R/part-karpo/decision_config.json < out/parity.requests.jsonl > out/karpo.tokens.jsonl 2> out/karpo.err; echo karpo rc=$?
time bin/gemma_token_count_probe $M/utopia-vocab-only.gguf $R/part-utopia/decision_config.json < out/parity.requests.jsonl > out/utopia.tokens.jsonl 2> out/utopia.err; echo utopia rc=$?
wc -l out/*.tokens.jsonl
