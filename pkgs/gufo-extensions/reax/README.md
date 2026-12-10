# Native REAX 1.4 reference extension

This preparation implements the full three-member decision ensemble through
Gufo's native decision-provider API. Utopia and Karpo use adapted native Gemma
backbones; D3 uses the Perplexity extension's native Qwen engine. Each member
loads and releases its GPU weights inside `Run`, before the next member runs.
Construction, artifact validation, tokenization and request planning are CPU-only.

The default profile uses model ID `reax14-native-reference` and precision
`sequential-16bit-reference`. All profiles report `qualified: false`. GPU model
execution, numerical quality, peak memory and latency have not been measured.
Object compilation and CPU contract tests do not establish those properties.
The complete native module linked and loaded under CPU runtime isolation.
The reproducible Nix package uses Gufo's own matching SDK and
`withExtensionModules`; [BUILD.md](BUILD.md) records the commands and guarantees.

In the original reference profile, stored Utopia/D3 weights are BF16; the
donated execution paths include FP16
intermediates. Karpo uses its published NVFP4 values decoded to BF16 (W4A16),
without the release's W4A4 activation rounding. All three trained decision
heads remain FP32. These are numerical reference candidates, not an assertion
of Blackwell FP8/NVFP4 arithmetic parity or a reproduced leaderboard score.

The additional [quantization preparation](QUANTIZATION.md) audits existing
public quants and the Perplexity recipe, and adds explicit protected Q8
candidates for Utopia/D3. The reference profile remains unchanged. The latest
module build/load and its 94 source hashes are in
[`native-quantization-package-build.json`](evidence/native-quantization-package-build.json);
[`native-package-build.json`](evidence/native-package-build.json) records the
initial reference-only build.

## Source and artifacts

Gufo is pinned to `06aea4c2a05a199eb053e10a14ec6ee4b858673f` (0.41.0),
extension API 0.3.76. The release is
`decisionmodels/REAX-1.4@5fe7ccea482bc7d63c65296eae1df5763ce04564`;
its engine is `2cccfee650459a3f49fdf33cef1080ac12ac55f6`.
The donor file inventory and licence terms are in [NOTICE](NOTICE),
[LICENSES](LICENSES) and [the Gemma source record](src/gemma/donor/VENDORED.md).

`preparation/library-fetch-manifest.json` uses the existing NAS scoped Library
acquisition format. It is not imported into a production catalog or wanted set.
Model bytes stay outside Git and the Nix store. Source metadata, source hashes,
conversion validation and CPU checks are retained beside this package. All 280
pinned source files were acquired; all three native derivatives were converted
and archived in Library after independent full-copy SHA256 checks.
[`preparation/derived-artifacts.json`](preparation/derived-artifacts.json) records
their sizes, hashes, persistent paths and the external numerical fixture.
[`preparation/library-native-benchmark.json`](preparation/library-native-benchmark.json)
uses those persistent paths; the staged compute profile uses `/tmp` paths.
Neither profile starts a service.

The converters reuse Gufo's exact pinned llama.cpp converter at
`1579b02545274244eb159d204218d8dfab37baf0`. They add model contract metadata,
preserve the dedicated FP32 heads and adapt only the concrete missing layouts.
Karpo streams NVFP4 row chunks directly into the native GGUF writer. The native
writer's default lazy mode avoids a second full temporary copy; the optional
`--use-temp-file` selects its existing spool behavior. A small byte-equivalence
test compares those writer modes. Heavy conversions run on compute.

`tools/compute_python.py` records how this run reused an already installed
compute reference Python closure. It requires that specific local profile;
it is not a standalone dependency installer or a serving runtime.

## Profile and serving contract

[`preparation/native-profile.example.json`](preparation/native-profile.example.json)
shows the explicit local artifact paths. Relative paths resolve beside the
profile. The schema requires all three members and the pinned release. Its precision
label chooses a strict tensor policy and a distinct response model ID; it does
not infer precision from filenames or relax the reference guards. Gemma
sidecars must agree with the GGUF's complete trained code order and token IDs;
permuting valid pairs is refused. No factory downloads or loads GPU weights.

The native command is `gufo serve decision --model /absolute/profile.json`.
Gufo supplies `/v1/systemone`; there is no separate Python server. An explicit
`--context 100000` permits the release's long D3-only requests while the Gemma
members retain their 32768-token cap. Actual request size determines scratch
capacity. The default CLI context is a smaller operator-selected bound.

Mixing happens after each part's calibrated probabilities. Choice ties use
lexicographic keys; Score is the expected level index; Noul is P(true).
Planning refusals produce explicit partial coverage with renormalized weights.
Runtime failures propagate. Nothing silently truncates or drops a failed part.
This release is text Choice/Noul/Score; existing D3 Box/Track behavior is separate.

The D3 source's state-boundary search can match text inside its question header.
The native renderer uses the structural state boundary for that adversarial
case. Expanded fixtures retain both results as a deliberate fidelity exception.
Ordinary prompts, token IDs and branch boundaries match the reference fixtures.

## CPU checks and later qualification

The standalone host probes require an SDK source and Gufo's built Rust archive:

```sh
cmake -G Ninja -S . -B /tmp/reax-host-build \
  -DGUFO_SOURCE_DIR=/absolute/pinned/gufo \
  -DGUFO_RUST_LIBRARY=/absolute/libgufo_rust.a
cmake --build /tmp/reax-host-build --parallel 2
runtime-test -- ctest --test-dir /tmp/reax-host-build --output-on-failure
```

Run compilation and expensive checks on strix-coordinator via `fleet-exec`.
Check its `/nix` free space before every `nix build`; stop below 25 GB.
The standalone flake builds only this preparation package and changes no host.
The repository's main flake and service declarations remain unchanged.

The retained checks cover the upstream mixture, Python-compatible typed JSON,
exact tokenizer/layout fixtures, original segmented versus native virtual
attention masks, NVFP4 known vectors and official CPU quantizer comparisons,
and converted artifact/head/geometry checks. Follow the receipts for their
precise input and source scope. The actual native weight binders accept all
three complete derivatives. Separate conversion checks compare every FP32
readout value and sampled converted backbone values with their sources.

[`preparation/reference`](preparation/reference/README.md) retains 23 official-
source CPU boundary checks, reproduced byte-for-byte twice, with a 44-tensor
external fixture. These use small random backbones and synthetic inputs with
released geometries and real trained heads; they do not execute the complete
trained backbone. [`preparation/nvfp4`](preparation/nvfp4/README.md) is a separate,
unconnected activation-rounding candidate: 32 CPU cases match the released
software oracle bit-for-bit, and the gfx1151 HIP object compiles. GPU behavior
and complete W4A4 arithmetic remain untested.

Frozen quality inputs and the offline scorer
are in [tests/reax-decision](../../../tests/reax-decision/README.md).

The [manual GPU qualification recipe](preparation/GPU-QUALIFICATION.md) uses
the immutable built package, a fresh evaluator checkout and persistent profile.

GPU qualification must acquire the existing shared lock for the worker's whole
loading/inference/unloading lifetime and use the target's `runtime-test` with
its explicit GPU-device option. The evaluator can inherit the controller's
lock descriptor. This preparation does not queue that work or activate a route.
