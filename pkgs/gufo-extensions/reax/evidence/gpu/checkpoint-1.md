# Checkpoint 1 (2026-12-10)

Native component parity on the 44-row P-set for D3, Utopia and Karpo, all runs exit 0 with no errors. T1 passes for D3 (vs per-row and state-once Torch) and Karpo (vs Torch W4A16). T1 for Utopia is not possible: the Torch Utopia reference is blocked on host memory (G1). T2 per member passes for all three. Offline mixed T2: mean |dp| passes, argmax agreement 98.86% (87/88 units) misses the 99.0% limit by one flip: the Karpo flip GPQA-Diamond:test:50 (margin 0.071), which the Torch W4A16 reference reproduces.

## Inputs

- G0: {"file": "evidence/gpu/g0-smoke.json", "note": "as-built per-request reload ~35-40 s per request, rc 0, peak GTT 58.1 GiB"}
- G1_noise_floor_d3: {"rows": 44, "units": 99, "mean": 0.00024398564275032378, "p99": 0.006027797939928359, "max": 0.02308060151816005, "flips": 0, "flip_detail": []}
- G1_d3_ref_vs_published: {"row": {"rows": 40, "units": 88, "mean": 0.0010700035137080164, "p99": 0.03164448938318713, "max": 0.11798912638393422, "flips": 0, "flip_detail": []}, "state_once": {"rows": 40, "units": 88, "mean": 0.0011162022568404473, "p99": 0.028594104354326827, "max": 0.10866105880323229, "flips": 0, "flip_detail": []}, "note": "40 published rows (88 units) in the P-set; plan said 28. Expected mean<=0.01: met."}
- G1_utopia: "blocked: Torch BF16 load aborts at the 10 GiB MemAvailable guard (exit 75 twice); no Utopia T1, no Utopia reference traces"
- G1k_karpo_w4a16: {"file": "evidence/gpu/g1k-karpo-reference.json", "t2_vs_published": "mean 0.0015960, flips 1/88 (GPQA-Diamond:test:50, margin 0.0705)"}
- S2_token_parity: {"file": "evidence/gpu/s2-token-parity.json", "result": "2878 rows: Gemma 2878/2878; D3 2875/2878 (3 combining-mark rows, native one lower)"}
- S3_replay: {"file": "evidence/gpu/s3-official-mix-replay.json", "result": "140,620 rows, 0 mismatches, max error 1.1e-16"}
- O2_equivalence: {"file": "evidence/gpu/o2-karpo-converter-equivalence.json", "result": "passed: 410/410 projections (29,286,727,680 values) bit-identical to upstream NVFP4 dequant; 0 plain/f32/readout/rope mismatches; no GPU used"}

## G2 results

See `g2-component-parity.md` (parity tables, flips with margins, layer profiles, throughput, projected GPU hours).

## Resources

{"compute_nix_free_before_after": "44G before and after (this package used no Nix build)", "compute_tmp_refs_size": "129M refs, 1.7M out", "host_MemAvailable_min_GiB": {"d3u": 65.7, "utopia": 51.5, "karpo": 49.5}, "peak_gtt_GiB": {"d3u": 50.5, "utopia": 69.3, "karpo": 69.3}, "gtt_after": "17 MB"}

Contention incidents: none. Failures: [{"what": "G1 Utopia Torch reference", "logs": "out/g1-utopia-20261210T121107Z and 121743Z", "cause": "host MemAvailable guard 10 GiB"}, {"what": "G1k first two Karpo attempts", "logs": "out/g1-karpo-w4a16-20261210T122504Z, 122648Z", "cause": "fixed in karpo_reference.py"}]

## Commits since e6511a65

69d5c24f, ea3075ec, 00307db6, 8cf3919c, 8d27b8f2, 4b581850, 4b353876, ca11b80d, b180e588, 77dcd16b, 175f4c61, 628a10c9, cb992d3d, 124bc530

## Unverified

- No Utopia Torch T1 or layer comparison.
- Native Karpo is the BF16 dequantised NVFP4 (W4A16); the release runs W4A4.
- Capacity invariance of the resident engine (context 8192) not compared with the integrated per-request path.
- P-set is 44 rows (40 with published references); mixed agreement has resolution 1/88.
- No labels; throughput is on the P-set mix, not S-main; native D3/Gemma timings include nothing but forward and decode.
- Traced requests were run in a separate process and their probabilities were not compared with the untraced pass.
