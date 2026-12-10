# Gemma implementation source

Selected files come from `franzmoca/gemma4-gufo-extension` at
`a71716a9d739a000157202b603dd337272265db5` (published 0.2.2).
The MIT licences for Francesco Moca and the copied Gufo kernels are retained
under the package's `LICENSES/` directory. Kernel headers retain their deeper
upstream revisions.

The namespace is mechanically changed from `gufo::models::gemma4` to
`reax::gemma::native_donor` throughout this copy. The native decision wrapper
also uses the new namespace. This permits coexistence with the original Gemma
extension without duplicate C++ symbols.
Names inherited from the original enclosing `gufo` namespace are explicitly
qualified (`core`, `hip`, `ext`, `cache`, `json`, `quant`, `sampling` and
`ReasoningOptions`). This changes name lookup only, preserving the operators.
`QuantizedRowBytes` and `QuantizedBlockElements` use their pinned Gufo 0.41
public location in `gufo::core`;
the copied projection and quantized block layouts are unchanged.

The only numerical/execution changes in this donor copy are in
`hip/executor.cpp` and `hip/executor.hpp`: `ForwardDecision` runs a full virtual
branch with explicit global attention bounds; `ReadDecisionHidden` copies the
final normalized states at the requested rows. Native projection, rotary,
normalization and attention operators remain the donor's implementations.
The final hidden-state BF16 boundary and dedicated FP32 decision head live
in the adjacent REAX wrapper and decision contract.

The registry-reviewed 0.2.0 source is
`8dcfdbb8fe75cc98e4f44cf739bbb3b49ea41207`. A read-only comparison with 0.2.2
found dense attention, executor and device-model code unchanged. The copied
newer tokenizer accepts optional literal spans (empty for this renderer).
MoE files contain a newer nonfinite-routing fix; REAX selects dense 31B only.
This does not claim that the registry reviewed the newer release.

Layer traces (2026-12-10) add no donor change. REAX's `Engine::Forward` sets
the donor's existing `Executor::SetTapSink` (its per-layer DFlash feature tap)
only for a traced request and clears it afterwards. `ForwardImpl` calls the
tap after each layer's `PostFeedForwardNorm`, so the copied `x_` row is that
decoder layer's output residual (post-feed-forward norm added, layer scale
applied). The REAX sink copies the marker row with `hipMemcpyAsync` on the
executor stream and synchronizes before the next layer reuses `x_`. Executor
arithmetic, kernels and launch order are unchanged; untraced forwards never
set a sink. See `../../TRACES.md` for the boundary definitions.
