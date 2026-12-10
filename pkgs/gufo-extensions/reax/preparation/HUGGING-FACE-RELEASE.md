# Conditions for a Hugging Face package

Tom is willing to publish a native package once the selected approach is
justified for his 128 GB Strix Halo. No Hugging Face upload or repository
creation is authorized by the current preparation, and none has occurred.
Q8 artifacts are candidates, not a certified best configuration.

The 16-bit sequential reference remains the primary fidelity baseline.
Quantization is an optional tradeoff. Producing a standard Q8 file is routine;
choosing a good tensor policy, preserving the trained decision contract and
establishing actual model quality require separate evidence.

## Select the artifact using GPU evidence

Compare the retained reference, protected D3-Q8 and protected U+D-Q8 profiles
on the same Strix and the same frozen requests. Keep Karpo unchanged initially.
First establish native component correctness against the official reference;
then measure additional quantization drift against the native 16-bit baseline.
A successful artifact conversion does not establish either comparison.

Required evidence includes:

- Actual component logits/probabilities, with exact prompts, masks, positions,
  option order, softcaps and temperatures fixed.
- Held-out decision quality using the unchanged public Decision Index suite;
  per-task results, failed/missing answers and probability/calibration drift.
  The private Full score cannot be recreated from public fixtures.
- Multi-question behavior, coverage boundaries, long-input refusals/partial
  results, and repeated load/unload operation.
- Measured peak memory and latency with the same storage/staging policy and
  separate cold-load, warm-load and steady execution results. For Tom's
  stated quality-first target,
  a smaller or faster artifact does not win by itself.
- A recorded comparison with the published FP8/NVFP4 serving arithmetic.
  Integer Q8 is different; a higher storage bit count does not prove a better
  decision score. Lower-bit experiments need their own evidence.

Choose the best demonstrated configuration for those priorities, and state
what was compared. Finite tests cannot certify the best possible format across
all future workloads. If Q8 has no justified advantage, retain the higher
precision candidate instead of publishing Q8 merely because a donor did so.

## Package the selected result reproducibly

Follow the PPLX extension's separation between native runtime and immutable
Hugging Face artifacts. A release should contain:

- The selected per-member GGUFs, exact trained FP32 decision heads, the pinned
  two Gemma decision sidecars and a portable relative-path ensemble profile.
- Source checkpoint/release revisions, every artifact SHA256, converter and
  quantizer revisions, exact argv/tensor policy and preserved upstream notices.
- A model card naming storage types and actual runtime arithmetic, including
  Karpo's W4A16 versus W4A4 distinction wherever applicable.
- The tested Gufo/extension versions, context/coverage limits and hardware,
  quality/memory/performance receipts with their scope and limitations.

Once an upload exists and its revision is immutable, pin its real file URLs,
sizes and SHA256 in the extension's native model-artifact declaration, following
PPLX's `models.lock.json` pattern and the exact installed Gufo schema. No guessed
Hub revision, public-ready model identifier or automatic installer is added now.
The current Library profiles use fleet paths and are development profiles;
those absolute paths must not be shipped as the portable Hub profile.
