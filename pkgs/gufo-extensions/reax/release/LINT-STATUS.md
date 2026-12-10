# Lint status of the exported tree

Last run: `export_release.py` and `lint_release.py` on the development branch head
`93d054e5` plus this package. Every remaining finding is owned by a later package and
disappears when that package lands; the lint must pass on the final export.

| Rule | Where | Fixed by |
| --- | --- | --- |
| CALL `NIX_BUILD_CORES` | `extension.cmake` | E4 (moves the job pool to `cmake/dev.cmake`) |
| CALL `getenv` | `src/core.cpp` (`REAX_TRACE_DIR`) | E4 (moves it to `src/dev/`) |
| CALL `setenv` | `tests/core_test.cpp` | E4 (moves the trace tests to `src/dev/dev_test.cpp`), then C5 |
| PROFILEID | `src/core.*`, `src/profile.hpp`, `src/TRACES.md` | E4 (to `src/dev/`) |
| PROFILEID | `src/gemma/member.cpp`, `src/d3/member.cpp` (trace schema id) | E5 (resolves these two files) |
| PROFILEID, HOSTPATH, HOSTNAME | `tests/core_test.cpp`, `tests/profile_test.cpp`, `tests/cpu_profile_construction.py`, `tests/differential_sidecar.py` | C5 (owns `tests/`; dev-only Python checks are removed or reworked) |
| MISSING | `models.lock.json` | C3 |
