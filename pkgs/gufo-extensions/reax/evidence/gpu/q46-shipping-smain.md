# Q46: integrated resident REAX ensemble, shipping configuration, S-main 344 vs published

Status: final, 344/344 rows. Module wp/R4/ext-r4on (source = e4120076 apart from test wiring; Gemma shared-prefix reuse ON), model /tmp/reax-release/REAX-1.4 (U/D Q8_0 at load, Karpo packed NVFP4 W4A16, one process), --context 32768, `gufo decide --jsonl` through the kit (r4_passes.sh, steps q46-smain-01..04, resumable). Rows: first 344 of smain.requests.jsonl (order checked against smain.manifest.json by run_id). Options aligned by key; noul as {false:1-p, true:p}. Analysis: `q46-analyze.py` (uses tests/reax-decision/compare.py T2; figures cross-checked against it).

## T2 per member (1538 questions each)

| member | mean abs dp (bar) | p99 | max | mean KL | flips (rate, Wilson 95) | max flip published margin | tokens equal | verdict |
|---|---|---|---|---|---|---|---|---|
| utopia | 0.00282 (0.005) | 0.0421 | 0.237 | 0.00088 | 6 (0.39%, 0.18-0.85%) (bar 1.5%) | 0.079 | 344/344 | PASS |
| karpo | 0.00440 (0.01) | 0.0796 | 0.312 | 0.00281 | 14 (0.91%, 0.54-1.52%) (bar 1.5%) | 0.404 | 344/344 | PASS |
| d3u | 0.00336 (0.005) | 0.0602 | 0.366 | 0.00139 | 9 (0.59%, 0.31-1.11%) (bar 1.5%) | 0.053 | 344/344 | PASS |

## Integrated answers

Mixed agreement 1530/1538 = 99.48% (Wilson 95%: 98.98-99.74%), bar 99.0%: PASS. Mixed mean abs dp 0.00249 (bar 0.004). Coverage: native {'all': 344}, published {'all': 344}, differing rows 0. Flips by driver: {'karpo': 1, 'd3u': 5, 'utopia': 2}.

| row id | question | published margin | native margin | driver |
|---|---|---|---|---|
| 2:ToolRet-retrieval:ToolRet-retrieval:ultratool:ultraTool_query_448:ch | doc_27 | 0.035 | 0.055 | karpo |
| 33:SATA-Bench:SATA-Bench:test:441 | option_3 | 0.069 | 0.026 | d3u |
| 36:BRIGHT-retrieval:BRIGHT-retrieval:sustainable_living:96:chunk0 | doc_25 | 0.008 | 0.002 | d3u |
| 38:ACOS-category-sentiment:ACOS:category-sentiment:Restaurant-ACOS:res | SERVICE#GENERAL__sentiment_positive | 0.046 | 0.002 | utopia |
| 36:BRIGHT-retrieval:BRIGHT-retrieval:sustainable_living:69:chunk0 | doc_16 | 0.006 | 0.062 | d3u |
| 2:ToolRet-retrieval:ToolRet-retrieval:toolink:toolink_query_325:chunk0 | doc_7 | 0.040 | 0.014 | utopia |
| 38:ACOS-category-sentiment:ACOS:category-sentiment:Restaurant-ACOS:res | DRINKS#PRICES__sentiment_negative | 0.039 | 0.042 | d3u |
| candidates-v3:57:4256 | q | 0.000 | 0.002 | d3u |

All mixed flips have published margin below 0.07 (low-margin). Karpo has the single largest member-level flip (published margin 0.404, ContractNLI) but it does not move the mix.

## Throughput and memory

- Load (spawn to first answer): 90 s, 100 s, 64 s, 69 s over 4 chunks (127, 62, 151, 4 rows).
- Per-request wall, 340 steady rows (first row of each chunk excluded): mean 12.17 s, median 4.32, p90 26.80, max 111.3. Single-question rows (263) mean 6.64 s; multi-question (77) mean 31.05 s.
- Official tokens/s: 130 (Utopia-token basis, comparable to G2b's 71); 1380 summed over the three members.
- run_ms shares: utopia 31.7%, karpo 36.7%, d3u 31.6%.
- Peak GTT 82.79 GiB; minimum MemAvailable 24.68 GiB (kit mem.tsv, all chunks).
- G2b Utopia alone, per-question path: 22.34 s/row on the same rows. The three-member ensemble with reuse ON is 12.17 s/row.

## Not verified / caveats
- Chunk 02 ended rc=143 (SIGTERM, not issued by Q46, cause not investigated, no contention flag); the resumable driver continued, rows are unaffected (token counts equal on all 344, 0 errors, 0 engine errors).
- The 172-row interim Q46.json was not written separately: rows were consumed faster than the interim step ran; only the final analysis exists.
- Prefix reuse on means multi-question rows are not bitwise to the per-question path (R4 T3 evidence).
- Raw results: NAS .../gpu-qualification-20261210/refs/q46-smain/. No benchmark text is in Git.
