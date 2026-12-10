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

## Fallback: upload converted GGUFs under mecattaf (NOT executed)

Nothing below has been run. It applies only if the fallback trigger fires:
the official release files (`decisionmodels/REAX-1.4@5fe7ccea482bc7d63c65296eae1df5763ce04564`,
pinned in `models.lock.json`) turn out to be unusable as the runtime input for
a member and a converted GGUF measurably wins on the recorded evidence. Tom
runs every step himself and approves each one; do not create the repository,
upload, or accept any terms on his behalf. The default release needs none of it.

Example for Utopia (repeat per member; Karpo stays on its packed NVFP4 files
unless its own evidence says otherwise).

1. Check the identity and the staged file. The login must be exactly `mecattaf`.

   ```
   hf auth whoami
   sha256sum /mnt/library/weights/reax-utopia-native-q8-candidate/utopia-Q8_0-f32readout.gguf
   ```

   The digest must equal the one recorded in
   `evidence/gpu/c1-staging.json` and the matching `preparation/*-q8-archive.json`.
2. Create the repository (private first), then upload the GGUF, a model card
   that states the storage types and the runtime arithmetic, the unchanged
   upstream `LICENSE`, `NOTICE`, `ATTRIBUTION.md` and `UPSTREAMS.json`, and a
   `PROVENANCE.json` with source revision, converter and quantizer revisions and
   the tensor policy:

   ```
   hf repo create mecattaf/REAX-1.4-GGUF --type model --private
   hf upload mecattaf/REAX-1.4-GGUF /abs/path/staging/. . --repo-type model \
       --commit-message "REAX-1.4 members as GGUF (Q8_0, f32 readout)"
   ```

   Staging directory layout: `part-utopia/utopia-Q8_0-f32readout.gguf`,
   `part-d3u/d3-ultra-Q8_0-conservative-f32readout.gguf` and the root files.
3. Make it public only after the model card and licences have been read, then
   copy the commit hash from the repository's commits page. A branch name is not
   a revision: the lock accepts only a 40-hex commit.
4. Replace the member in `extension.json` (`models[0].components`): keep the
   official component for the members that stay, and change the replaced
   member's source and globs, for example

   ```
   {"role": "utopia", "option": "--utopia", "install": "required",
    "entry": "part-utopia/utopia-Q8_0-f32readout.gguf",
    "source": {"hf": "mecattaf/REAX-1.4-GGUF", "revision": "<40-hex commit>"},
    "include": ["part-utopia/*.gguf"], "exclude": []}
   ```

   and remove `part-utopia/*` from the `weights` component's `include`. The
   `--utopia` option must be one the provider declares; `--model` must stay on
   exactly one required component.
5. Regenerate and check the lock with Gufo's tool, anonymously for a public
   repository (no token in the environment), then export and lint:

   ```
   python3 tools/models/lock.py <dir-with-extension.json>
   python3 tools/models/lock.py --check <dir-with-extension.json>
   ```

   Compare every new `size` and `sha256` with step 1 before committing. The new
   lock entries then look like:

   ```
   "utopia": {"source": {"hf": "mecattaf/REAX-1.4-GGUF", "revision": "<40-hex>"},
              "include": ["part-utopia/*.gguf"], "exclude": [],
              "files": [{"path": "part-utopia/utopia-Q8_0-f32readout.gguf",
                         "size": <bytes>, "sha256": "<64-hex>"}]}
   ```
6. Offline pre-seed for a machine that already holds the files:
   `release/tools/preseed_hf_cache.sh SOURCE LOCK CACHE` links them into
   `$HF_HUB_CACHE/models--mecattaf--REAX-1.4-GGUF/blobs/<sha256>`, so
   `gufo model install` reuses them without a download.
