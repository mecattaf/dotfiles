# D3-Ultra decision route (retired 2026-12-10)

Tom, 2026-12-10: "let's completely remove the d3 on vllm route then. not only
is it non-standard, but the model itself is inferior anyway to the one i m
building custom for gufo extensions."

From 2026-11-01 to 2026-12-10, strix-coordinator served D3-Ultra BF16 through
`vllm-srun`, the vLLM Semantic Router project's native decision worker
(Semantic Router `62c4f39e35aa2dfe929eb18223a7509ebeff6563`, PyTorch 2.13 /
ROCm 10.1 wheels). llama-swap started it as `d3-ultra`, and callers reached it
at `/upstream/d3-ultra/v1/systemone`. It was the fleet's one inference route
outside Gufo. It had its own Python/ROCm stack and its own launcher with a
memory guard. It also turned off llama-swap's `MemoryDenyWriteExecute`
protection for PyTorch/Triton JIT.

## What remains

- The model bytes. The `d3-ultra-bf16` row stays in
  `lib/decision-models.json`: revision `52ba9e7a00402f9560c7fba8c039608e7ddee7fb`,
  36 files, 52,199,363,315 bytes. The NAS Library copy also stays, and
  strix-coordinator keeps an explicit loan in
  `hosts/strix-coordinator/default.nix`. The same checkpoint is the D3 member
  of the REAX 1.4 decision ensemble: its shard, readout, tokenizer and config
  hashes match this artifact. No route serves it on its own.
- llama-swap still runs with `MemoryDenyWriteExecute = false`, now set in
  `modules/gufo.nix`. Every Gufo route has only run that way. Restoring the
  nixpkgs default needs one cold load of each route on the GPU first.
- The evidence: the [native qualification receipt](d3-native-qualification-2026-11-01.json)
  and the [comparison archive](d3-qualification/2026-11-01/README.md). They
  measured functional behaviour, memory and model swapping on gfx1151. They
  did not measure decision quality.

The module, package, wheel pins and tests are in Git history at `3fbd619f`:
`modules/d3-decision.nix`, `modules/d3-decision-supervise.sh`,
`pkgs/vllm-srun` and `tests/d3-decision`.

## What replaces it

REAX 1.4 is being ported as a native Gufo extension. It will be a Gufo route
behind the same llama-swap, with its bytes acquired on the NAS and borrowed
like every other model. The pinned Gufo 0.41.0 already provides
`gufo serve decision` and `POST /v1/systemone`. No decision route is served
until then.
