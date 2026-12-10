# G2: native component parity on the P-set (2026-12-10)

Setup: dev module (O1), component reference profiles, `gufo decide --jsonl --context 8192`, resident member (`engine_loads` 1), 44 P-set rows per member, plus a second traced process over the 5 trace-flagged rows. Jobs g2-native-{d3u,utopia,karpo}, all rc 0, no contention, 0 per-request errors, token counts equal official on 40/40 rows each. Full machine-readable results: `g2-component-parity.json`; tooling: `g2-analyze.py`, payload `preparation/gpu/payloads/g2_native.sh`.

| member | job | peak GTT | min MemAvail | first request (incl. load) | steady s/request | official tokens/s |
|---|---|---|---|---|---|---|
| d3u BF16 | 135 s | 50.5 GiB | 65.7 GiB | 12.8 s | 2.37 | 956 |
| utopia BF16 | 246 s | 69.3 GiB | 51.5 GiB | 14.3 s | 3.80 | 248 |
| karpo (NVFP4 dequantised to BF16) | 247 s | 69.3 GiB | 49.5 GiB | 14.3 s | 3.78 | 250 |

## T1, native vs same-GPU Torch (per member, 99 units)

| member vs reference | mean dp | p99 | max | flips | verdict |
|---|---|---|---|---|---|
| d3u vs Torch per-row | 0.000167 | 0.0040 | 0.0134 | 0 | pass (also within 2x noise floor + 0.001 = 0.001488) |
| d3u vs Torch state-once | 0.000206 | 0.0048 | 0.0191 | 0 | pass |
| karpo vs Torch W4A16 | 0.000443 | 0.0094 | 0.0922 | 0 | pass |
| utopia | not evaluated: Torch BF16 Utopia reference blocked (G1) | | | | pending |

## T2, native vs published release arithmetic (40 published rows, 88 units)

| member | mean dp (limit) | max | flips (limit 1.5%) |
|---|---|---|---|
| utopia | 0.001116 (0.005) | 0.089 | 0 |
| d3u | 0.001104 (0.005) | 0.118 | 0 |
| karpo | 0.001655 (0.010) | 0.201 | 1/88 = 1.14%: GPQA-Diamond:test:50, margin 0.0705 |

Offline mixed (native parts mixed with mix.py, coverage rule of the published row): mean dp 0.001036 (limit 0.004, pass); argmax agreement 98.86% = 87/88 (limit 99.0%, MISS by one unit). The single disagreement is the Karpo flip above; Torch W4A16 (G1k) flips the same unit, so it comes from W4A16 versus the release's W4A4, not from native numerics. Thresholds were not loosened.

## Layer profiles (traces, 4 traced questions per member that has them)

Traced: BANKING77:test:511, future-reference-request (2 questions), BFCL simple_365. SATA-Bench:340 and calibration:56 were not traced (more than 4 questions or above 4,096 tokens, per TRACES.md).

- d3u vs Torch per-row: max layer rel L2 0.0096 to 0.0135, min layer cosine 0.99991, final-hidden cosine at least 0.99995, raw logit max abs delta 0.032 to 0.070.
- karpo vs Torch W4A16 (native logits soft-capped at 30 to match): max rel L2 0.016 to 0.031, final-hidden cosine at least 0.99995, logit max abs delta 0.041 to 0.201.
- utopia: native traces exist (refs/native-utopia/traces); no Torch counterpart.
- The "first jump layer" criterion fires at layer 0 or 1 on most units, because the first positive increment is tiny. It is not usable at this noise scale; errors grow smoothly. Karpo timeliness shows a jump at layer 9 (max rel L2 0.0185).

## Projected GPU hours, S-main, member-resident ensemble (3 members sequential per request)

| requests | flat (P-set mean 9.95 s) | token-scaled (about 25 s, pessimistic) |
|---|---|---|
| 172 | 0.48 h | 1.20 h |
| 344 | 0.95 h | 2.39 h |
| 860 | 2.38 h | 5.98 h |

Add about 12 s per member load. S-main rows are longer than the P-set (mean official tokens D3 12,354, Gemma 1,508 vs 2,325 and 984), and the longest need a context above 8192 (not measured here), so the true figure is between the two columns.

Unverified: see `checkpoint-1.json` "unverified".
