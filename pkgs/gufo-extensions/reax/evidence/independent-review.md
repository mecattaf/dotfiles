# Independent native REAX review — 2026-12-10

Reviewed the evolving source in `/tmp/reax-dotfiles-prep/pkgs/gufo-extensions/reax`
and `tests/reax-decision`, without using a GPU, starting services or changing
production configuration. Root remains responsible for the complete extension
build and final evidence integration. This is a source/CPU contract review,
not model quality, numerical backbone parity or performance qualification.

## Findings and disposition

1. **Build blocker: copied Gemma namespace assumptions.** The mechanical rename
   from `gufo::models::gemma4` to `reax::gemma::native_donor` left unqualified
   `core::`, `hip::` and `ext::` references that had relied on the original
   enclosing `gufo` namespace. The live tokenizer includes chat_template.hpp,
   so its `ext::ChatMessage` and `ext::ChatTool` names were also affected.
   Root qualified the Gufo namespaces, including cache/json/quant references.
   The renamed tokenizer/protocol/core now compile in the independent CPU
   regression binary. The complete HIP link remains the integration build's
   responsibility.

2. **P2: Gemma sidecar was not bound to trained readout row order.** The original
   Protocol constructor checked that each supplied code matched its supplied
   token ID, but did not check those arrays against the converted GGUF. Jointly
   permuting all 255 code/ID pairs passed those checks and changed prompts
   while the trained head rows stayed in their original order. A changed marker
   also passed and changed input escaping. The old native Protocol probe
   reproduced both cases successfully; evidence is
   `/tmp/reax-native-review/gemma-sidecar-repro.json`.

   Root added CPU-only `ValidateSidecar(reader, config)` and invokes it from the
   member factory before model upload. It compares all code/ID entries to the
   GGUF metadata, accepts signed/unsigned metadata integer arrays, and requires
   the pinned `<mask>` marker. Root also added complete CPU ModelWeights::Bind,
   dense geometry, FP32 head and BF16/F32 reference format checks before HIP.

   The independent final regression passed **6/6 cases**: pinned sidecar accepts;
   jointly permuted code/ID arrays, ID-only permutation, changed marker, missing
   marker and missing code reject. No model weights or GPU were loaded. Receipt:
   `/tmp/reax-native-review/gemma-sidecar-guard.json`; tested source hashes:
   `/tmp/reax-native-review/guard-tested-source-sha256.txt`.

No additional high-confidence mathematical correctness blocker was found in the
reviewed native contracts. This statement does not substitute for GPU validation.

**Resolved addendum: artifact pathname reopening (P2).** Root identified and
the independent review confirmed that GemmaMember originally validated one
reader but Run constructed Engine from the pathname again. An atomic file
replacement or symlink retarget could then select a different inode after
validation. The final implementation holds a shared immutable GgufReader and
passes that same reader to Engine, matching D3. The final 94-file package
source receipt includes this change. This fixes pathname replacement, while
continuing to rely on the established immutable-artifact contract against
in-place mutation or truncation.

## Checked contracts

- The core requires exactly utopia, karpo and d3u with equal weights, plans every
  member before execution, and renormalizes only when planning rejects a whole
  request. Member execution failures escape; they do not silently reduce the
  ensemble. Choice tie order and score/noul extraction match the reference.
- Member factories map local artifacts and build tokenizers on CPU. Plan only
  renders/tokenizes. The factories do not call HIP or create an Engine. Each Run
  creates a local Engine, performs synchronous readout, and destroys it before
  the next member. This avoids three BF16 backbones being resident together.
- Gufo's existing WeightUpload uses bounded 16 MiB staging slots and disk reads;
  it does not pin/touch the entire mapped checkpoint payload. Its destruction
  waits for in-flight copies before freeing destination buffers.
- Gemma's virtual branch expansion is mathematically valid for the source mask:
  shared rows see only shared rows, a branch sees shared plus itself, global
  layers are bidirectional, and local layers remain causal/window1024. The
  existing key_ends API can express those bounds. The kernel's block upper
  bounds and per-row masks accommodate the shared/branch transition; the local
  ring is sized as window+max_rows and does not wrap over a whole virtual input.
- Root's new Gemma Run capacity `max(position+1)` equals the largest expanded
  virtual sequence length: shared positions are 0..S-1 and each branch restarts
  at S. It remains sufficient across partitioned multi-question sequences and
  avoids reserving every caller's maximum context for short inputs.
- D3 uses 64 layers once, prefix-bidirectional full attention, causal recurrent
  state, copied prefix convolution/recurrent state for isolated suffixes, and a
  dedicated FP32 255-row head. Native packing retains each complete item and
  its shared prefix; ordinary/single-item caps are explicit.
- Typed JSON serialization is isolated in the shared Python-compatible formatter.
  Exact native token/layout evidence already retained by the implementation lanes
  includes floats, very large integers, Unicode and an adversarial D3 state-boundary
  case. The latter is a deliberate structural correction to an upstream search
  ambiguity and needs to remain documented as a fidelity exception.
- The profile resolver performs bounded local metadata reads and validates all
  three member paths, source release and explicit reference precision. There is
  no service lifecycle, download, production route mutation or GPU call there.
- The updated NOTICE and retained licence files identify the PPLX/Gufo/
  DiffusionGemma/Gemma/REAX/D3/Karpo reuse chains. Current published Gemma 0.2.2
  is distinguished from the older registry-reviewed revision; root's comparison
  found the relevant dense device/attention/executor kernels unchanged before
  local decision adaptations. This is an attribution inventory, not legal advice.

## Checks run independently

Added, with root authorization:

- `tools/gemma_sidecar_probe.cpp`: CPU-only direct binding guard probe.
- `tests/differential_sidecar.py`: six mutation/positive cases, raw refusal
  messages and configuration digest retained.

Compiled on strix-coordinator with GCC 15.3.0, Gufo SDK
`06aea4c2a05a199eb053e10a14ec6ee4b858673f`, the existing Gufo Rust archive,
and CMake 4.4.4/Ninja 1.13.2. Test used the actual 15,787,683-byte vocabulary
GGUF and pinned Karpo decision config SHA256
`9a4502700d4aca2d277d177d45d886c5e7525c71e5c483bba77f115b4a7f13af`.
Both probe execution and temporary-file cleanup ran through target runtime-test.

Two attempts with the Unix Makefiles generator failed with make reporting
`Alarm clock` and no compiler diagnostic. These failures were reported, not
suppressed or repaired by restarting services. A separate Ninja build succeeded.
The private build recipe remains `/tmp/reax-native-review/CMakeLists.txt` and
the successful binary is `/tmp/reax-native-review/build-sidecar-ninja/gemma_sidecar_probe`.

## Remaining qualification

No HIP kernel has been executed by this review. The stored BF16 artifacts run
through donor FP16 intermediate/KV paths; Karpo dequantization is W4A16 rather
than the release's W4A4, and the published U/D FP8 paths are not reproduced by
this baseline. These differences require component/layer probability and final
quality comparison, even though trained readouts stay FP32.

The full three-member factory and serving binary still need complete artifact
startup checks, GPU memory/allocator measurements, independent per-layer probes,
long-input/partial-coverage checks, unload/reload behavior and fixed-suite quality
results. The virtual expansion repeats shared computation, and sequential loading
pays disk latency; neither is a reason to drop a member. Peak memory and throughput
must be measured rather than inferred from the weight sizes or successful builds.
