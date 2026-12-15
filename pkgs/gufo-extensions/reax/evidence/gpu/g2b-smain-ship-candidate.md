# G2b: S-main prefix (344 rows), ship-candidate profiles, native vs published

Status: partial. D3 (Q8_0) and Utopia (Q8_0) done; Karpo skipped on the orchestrator's instruction (Q4 measures packed Karpo on the same rows). Offline mixed agreement is deferred to Q4.

Prefix: first 344 rows of `smain.requests.jsonl` (order equal to `smain.manifest.json` and `smain.official.jsonl`). Exclusions: none (all members `used` on all rows in the published run; max per-row D3 need 11,772 ids, Gemma max 12,748 official tokens). Contexts: D3 12288 (smallest 4096 multiple above 11,772; pack cap min(context,24576)), Gemma 32768. Single untraced pass, `decide_driver.py`, `engine_loads` 1 per job chunk, 0 errors.

## T2 against the published part_probabilities (units = questions, 1538 each)

| member | mean abs dp (limit) | p99 | max | mean KL | flips (rate, Wilson 95) | max flip ref margin | tokens equal | verdict |
|---|---|---|---|---|---|---|---|---|
| D3 Q8_0 | 0.00336 (0.005) | 0.0603 | 0.366 | 0.00139 | 9 (0.59%, 0.31-1.11%) (1.5%) | 0.053 | 344/344 | PASS |
| Utopia Q8_0 | 0.00282 (0.005) | 0.0417 | 0.237 | 0.00089 | 6 (0.39%, 0.18-0.85%) (1.5%) | 0.079 | 344/344 | PASS |
| Karpo | not run | | | | | | | n/a |
| mixed (agreement >= 99.0%) | deferred to Q4 | | | | | | | n/a |

All flips are at published margins below 0.08 (D3: 8 below 0.05, 1 below 0.10; Utopia: 5 below 0.05, 1 below 0.10). Options aligned by key, noul as {false:1-p, true:p}. compare.py's own exit code is 1 in the per-member files only because its mixed scope compares one member to the published mix; read the part scope.

## Throughput and memory (steady = all rows except the first row of each job chunk, which includes the weight load)

| member | context | rows | steady s/request mean (median) | official tokens/s | first request incl. cold load | peak GTT | min MemAvailable |
|---|---|---|---|---|---|---|---|
| D3 Q8_0 | 12288 | 344 (1 job, 1406 s wall) | 3.46 (1.23) | 4037 | 219 s (NFS cold read) | 32.2 GiB | 84.3 GiB |
| Utopia Q8_0 | 32768 | 344 (2 chunks: 194 rows hit max_s 5400 rc 124, resumed after another agent's jobs; 8382 s wall) | 22.34 (1.26) | 71 | 267 s (chunk 2 load row 475 s) | 77.9 GiB | 28.5 GiB |

Two-member total: 25.8 s per request. Karpo was not measured; if it costs about what Utopia does (same Gemma engine) the three-member sequential figure would be near 48 s per request on this prefix (assumption).

## Where Utopia's time goes (342 steady rows, 7640 s)

Time is driven by questions per row, not tokens alone:

| questions per row | rows | wall s | share | ms per official token | s per question |
|---|---|---|---|---|---|
| 1 | 264 | 504 | 6.6% | 2.3 | 1.91 |
| 2-8 | 31 | 290 | 3.8% | 5.7 | 2.26 |
| 9-19 | 27 | 1522 | 19.9% | 16.9 | 3.83 |
| 32-43 | 20 | 5324 | 69.7% | 28.9 | 7.55 |

- The 20 rows with 32 to 43 questions take 70% of the wall time at 29 ms per token, against 2.3 ms per token for single-question rows (264 rows, 6.6%). The 10 slowest rows (all 32 or 43 questions, 8.1k to 12.7k tokens, 265 to 398 s each) are 42% of the total.
- Benchmarks: ToolRet-retrieval 30%, ACOS-category-sentiment 22%, BRIGHT-retrieval 19%, ContractNLI 11%, Home-Appliance 7%: together 89%, from only 39 rows.
- Fit: wall = 10.7 ms x tokens + 4.50 s x questions - 14.4 s (R2 0.91). R2 for tokens alone 0.78, questions alone 0.85, tokens x questions 0.975 (0.84 ms per token per question). Cost tracks tokens times questions (hypothesis, not profiled: the Gemma path appears to pay a per-question cost that grows with row length), so a row of 32 questions and 12k official tokens (the official count is the sum over sequences) takes 6 minutes. D3, which shares the state across questions in a pack, does the same 79 multi-question rows at 6,877 official tokens/s.
- This is why the P-set projection (flat 3.8 s per request) was far too low for S-main. A shared-prefix reuse path for Gemma (R4) targets exactly these rows.

## Not verified here
- Karpo T2, mixed agreement and flip attribution by member (deferred to Q4 with packed Karpo).
- Gemma timing at context 8192 vs 32768 on identical rows (this run only had 32768).
- D3 at the larger pack cap (24576) was not timed; D3 numerics at context 12288 were not compared against another capacity.

## Files
`g2b-smain-ship-candidate.json`, `g2b-analyze.py`, payload `preparation/gpu/payloads/g2b_smain.sh`, launcher `preparation/gpu/g2b-launch.sh`. Raw: strix-coordinator `/tmp/reax-gpu-qualification/refs/native-smain-{d3u-d3u-q8,utopia-utopia-q8}/results.jsonl`, `out/g2b-smain-*`; NAS `/mnt/nas/models/weights/reax-native-reference-fixtures/gpu-qualification-20261210/`.
