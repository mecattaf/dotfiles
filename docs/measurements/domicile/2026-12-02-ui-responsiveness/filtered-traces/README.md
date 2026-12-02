# Derived, filtered Chrome trace exports

These are filtered timelines derived from the physical Intel full-motion and motion-off experiments. They are not complete original traces.

- Import the `.chrome.json` file into Perfetto or a Chrome trace viewer.
- Only a fixed list of task, layout, paint, animation and presentation span names is retained.
- Actor markers use five fixed labels and relative timing from the sanitized phase summary.
- Every event is a complete (`X`) event with relative microsecond timestamps. Process and thread IDs are pseudonymous. Categories contain only controlled role labels.
- No arguments, source metadata, URLs, text, key values, stacks, paths, original process IDs, or metadata (`M`) events are exported.
- Track identity and process names are intentionally incomplete; these files cannot replace the original trace for full diagnosis.
- Animation and submission-to-presentation spans include waits. They do not measure GPU execution or physical input-to-photon latency.
- This single fixed-order pair does not establish a regression or prove a general benefit from disabling motion. No matched pre-update trace exists.
- Source experiments used Domicile stable 69f8aa and its optimized engine 3838b395, not PR #2920.

Event counts:
- normal3: 51441 selected spans, 18 actor markers.
- motionoff2: 34538 selected spans, 18 actor markers.
