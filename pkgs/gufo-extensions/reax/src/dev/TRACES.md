# Native layer traces and part provenance

Diagnostics for qualification only. Nothing here changes an answer. Component
profiles and traces exist only in the development build (`REAX_DEV=ON`,
`src/dev`); the released extension has neither.

## Part provenance (every response)

`provenance.part_probabilities` is `{part: {question id: {option: p}}}`: each
used member's own calibrated distribution before the mixture, as in the
official run's provenance. `provenance.parts[part].tokens` is the official
`reax14_core.plan_part` count, the sum of the planned items' lengths, not
the packed forward:

- Utopia/Karpo: the summed length of every planned karpo-blocks sequence.
  One question is one block; several questions are one shared block plus
  branches, split into sequences that repeat the shared block when longer
  than the planner maximum. The official maximum is 32,768 tokens, and the
  native one is `min(--context, 32768)`. Split points (and so the count)
  match the official count only when `--context` is at least 32,768 or no
  split occurs.
- D3: the sum over questions of each full state+question row (header-v1),
  although the native forward encodes the shared state once.

The answers object and earlier provenance fields are unchanged.

## Component profiles

Schema `reax14-native-component-v1` has the ensemble profile's fields with
exactly one of `utopia`, `karpo` or `d3u` under `parts`. The precision name
selects that member's artifact policy as the ensemble applies it: Utopia Q8
only under `sequential-ud-q8_0-candidate`; D3 Q8 under either candidate;
Karpo only the reference. Other combinations are refused. Model IDs are
`reax14-component-<part>-reference` and `reax14-component-<part>-q8`.

The member is resident. Its engine is created at the first request with the
declared `--context` capacity (Gemma: at most 32,768; D3: at most 100,000)
and reused for the process lifetime. `provenance.resident` reports
`capacity_tokens` and `engine_loads`. A request that the planner refuses (or
a malformed request) receives `{"model", "error": {"type": "unsupported",
"message"}, "provenance"}` without `answers`. Gufo 0.41.0 `decide --jsonl`
ends its session on any provider exception, so this is how the session
continues. Execution failures still end the session. `provenance.component`
names the member, `coverage` is `component`, and `qualified` is false.

## Activation

Traces are off unless `REAX_TRACE_DIR` is set. A request is traced only if it
has at most 4 questions, and then only for members whose official `tokens`
count is at most 4,096. The other members are listed as skipped. Each traced
request gets a new directory `<REAX_TRACE_DIR>/<sequence>-<pid>-<fnv1a64>`.
The sequence is the 0-based count of requests this process has offered for
tracing (admitted ensemble requests and component requests), and the hash is
FNV-1a 64 of the request's compact JSON. The response names that directory in
`provenance.trace`. Without tracing, the response has no `trace` field and no
file is written.

The directory holds `index.json` (`reax14-native-trace-v1`: questions,
model, precision, per-part tokens and index paths) and one subdirectory for
each traced part. Each subdirectory has its own `index.json`
(`reax14-native-trace-part-v1`) and raw arrays. Every array is little-endian
float32 (`<f4`), C order, with its shape in the index.
Example: `numpy.fromfile(path, '<f4').reshape(shape)`.

## D3 boundary (`d3u/`, 64 layers, hidden 5120)

One unit per packed forward (`pack<N>`). The forward encodes the state once,
followed by each question branch with restarted positions.

- `layers` `[64, Q, 5120]`: the residual stream after layer `l`'s MLP
  (`x + mlp_out`, the decoder layer's output). It is read at each
  question's last token, which is the row the readout reads (`rows` gives
  the packed row indices).
- `final_hidden` `[Q, 5120]`: the final RMSNorm output at that row, rounded
  to BF16 exactly as the trained readout consumes it.
- `logits` `[Q, 255]`: the FP32 trained readout over all 255 codes, before
  temperature (1.046 for one question, otherwise 1) and the option softmax.

Torch side (S4, G1): hook each of the 64 decoder layers' output hidden
states at each question's last token. The Torch reference runs per row,
not state-once. The two layouts are equal in exact arithmetic, and T1
budgets their difference.

## Gemma boundary (`utopia/`, `karpo/`, 60 layers, hidden 5376)

The native engine runs each question as a virtual branch: the shared block
followed by that question's branch, with global shared rows bounded to the
shared keys. One unit per branch is written as `seq<S>-branch<B>`.

- `layers` `[60, 5376]`: decoder layer `l`'s output at the branch's marker
  row. This is the residual after the post-feed-forward norm is added and
  the layer scale is applied: what a forward hook on
  `Gemma4TextModel.layers[l]` returns.
- `final_hidden` `[5376]`: the final norm output at the marker row, in FP32
  before the readout's BF16 rounding.
- `logits` `[255]`: `bf16(final_hidden) @ readout.T` in FP32 over all 255
  codes, before softcap 30, temperature and the option softmax.

`layout_marker_row` is the marker's row in the official packed sequence
(`karpo_contract.Sequence_.markers`). `virtual_marker_row` is its row in the
native virtual branch. Torch side: hook the same 60 layers in the official
packed sequence and its segment mask, at `layout_marker_row`. In exact
arithmetic the two rows hold the same state.

Trace copies only add synchronizing host copies after each layer. The
probabilities of a traced request equal those of an untraced one.
