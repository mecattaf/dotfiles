# G1k: Karpo Torch W4A16 reference (2026-12-10)

Job g1-karpo-w4a16, rc 0, 283 s, 44 P-set rows shortest first. Weights: the released NVFP4 decoded on the GPU to BF16 (W4A16, BF16 activations), not the original BF16 Karpo.

- Load: 410/410 projections decoded on the GPU and SHA-256 verified against the O2 manifest. CUDA peak minus after-load 458,491,392 B, within the 807,862,272 B chunk bound. Host bound held. Load 154.9 s, run 123.4 s, peak GTT 67.9 GB, min MemAvailable 35.0 GiB.
- Tokens: 40/40 equal to the official counts (4 rows have none).
- T2 vs published, Karpo part (compare.py, 40 rows, 88 units): mean |dp| 0.001596 (limit 0.010), p99 0.0319, max 0.2036, flips 1/88 = 1.14% (limit 1.5%; GPQA-Diamond:test:50, reference margin 0.071), mean KL 0.0036. T2 karpo checks pass.
- T1 native vs Torch: not run, no native Karpo outputs from G2 yet.
- Two fixes to karpo_reference.py were needed (CUDA init before reset_peak_memory_stats; MATH SDPA for 512-wide heads, because the default ROCm dispatch fails with hipErrorProfilerNotInitialized). Details and failed-attempt logs are in g1k-karpo-reference.json.
- compare.py's mixed row is Karpo alone against the published mix and is not meaningful.
